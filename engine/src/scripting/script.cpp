#include "script.hpp"
#include "script2d.hpp"
#include "script3d.hpp"
#include "controls.hpp"
#include "script_audio.hpp"
#include "navigation.hpp"
#include <ifscape/sequence3d.hpp>
#include <ifscape/input_track.hpp>
#include "core/hash.hpp"
#include "scene/components.hpp"

#include <lua.h>
#include <lauxlib.h>
#include <lualib.h>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <initializer_list>
#include <stdexcept>
#include <utility>

namespace ifscape {
namespace {
using View = std::string_view;
constexpr size_t MiB = 1024 * 1024;
constexpr auto arrayType = "ifscape.array";
char nullMarker;
uint64_t vmCount = 0, vmBytes = 0;

void check(bool ok, View message) {
    if (!ok) throw std::runtime_error(std::string(message));
}

// Reject overlong sequences, surrogate code points and truncated sequences.
bool validUtf8(View text) {
    for (size_t i = 0; i < text.size();) {
        unsigned char first = text[i++];
        if (first < 128) continue;
        if (first < 0xc2 || first > 0xf4) return false;
        int count = first < 0xe0 ? 1 : first < 0xf0 ? 2 : 3;
        if (text.size() - i < size_t(count)) return false;
        unsigned char next = text[i];
        if ((first == 0xe0 && next < 0xa0) || (first == 0xed && next >= 0xa0) ||
            (first == 0xf0 && next < 0x90) || (first == 0xf4 && next >= 0x90)) return false;
        while (count--) if ((text[i++] & 0xc0) != 0x80) return false;
    }
    return true;
}

View stringAt(lua_State* L, int i) {
    size_t n;
    const char* str = lua_tolstring(L, i, &n);
    return {str, n};
}

void pushString(lua_State* L, View value) {
    lua_pushlstring(L, value.data(), value.size());
}

void validPath(View path, View root) {
    if (!path.starts_with(root) || path.size() > 240 || path.size() <= root.size() ||
        path.find_first_of(":\\") != View::npos || path.find('\0') != View::npos)
        throw std::runtime_error("expected a relative path under " + std::string(root));
    for (;;) {
        const auto part = path.substr(0, path.find('/'));
        check(!part.empty() && !part.ends_with('.') && !part.ends_with(' '), "invalid path component");
        if (part.size() == path.size()) break;
        path.remove_prefix(part.size() + 1);
    }
}

void validNumber(double n) {
    check(std::isfinite(n), "expected a finite JSON number");
    check(std::abs(n) <= 9007199254740991., "number outside the cross-platform JSON range");
}

int readOnly(lua_State* L) {
    return luaL_error(L, "attempt to change a read-only value");
}

int proxyLength(lua_State* L) {
    lua_pushinteger(L, lua_Integer(lua_rawlen(L, lua_upvalueindex(1))));
    return 1;
}

// The proxy has no own keys. Assigning even an existing key hits __newindex.
// The only accessible backing tables are the ones the host exposes here.
void freeze(lua_State* L, lua_CFunction writer = readOnly) {
    lua_newtable(L);                    // backing, proxy
    lua_createtable(L, 0, 3);
    lua_pushvalue(L, -3);
    lua_setfield(L, -2, "__index");
    lua_pushcfunction(L, writer);
    lua_setfield(L, -2, "__newindex");
    lua_pushvalue(L, -3);
    lua_pushcclosure(L, proxyLength, 1);
    lua_setfield(L, -2, "__len");
    lua_setmetatable(L, -2);
    lua_remove(L, -2);
}

void pushBacking(lua_State* L, int i) {
    if (lua_getmetatable(L, i)) {
        lua_getfield(L, -1, "__index");
        if (lua_istable(L, -1)) {
            lua_remove(L, -2);
            return;
        }
        lua_pop(L, 2);
    }
    lua_pushvalue(L, i);
}

int asString(lua_State* L) {
    int type = lua_type(L, 1);
    if (type != LUA_TSTRING && type != LUA_TNUMBER && type != LUA_TNIL && type != LUA_TBOOLEAN)
        return luaL_error(L, "tostring accepts only strings, numbers, booleans or nil");
    luaL_tolstring(L, 1, nullptr);
    return 1;
}

int format(lua_State* L) {
    luaL_checktype(L, 1, LUA_TSTRING);
    auto spec = stringAt(L, 1);
    for (size_t i = 0; i < spec.size(); ++i) {
        if (spec[i] == '\0') return luaL_error(L, "invalid format string");
        if (spec[i] != '%') continue;
        ++i;
        while (i < spec.size() && View("-+ #0.123456789").find(spec[i]) != View::npos) ++i;
        if (i >= spec.size() || View("%cdiouxXaAeEfgGqs").find(spec[i]) == View::npos)
            return luaL_error(L, "invalid or disabled format conversion");
    }
    int n = lua_gettop(L);
    for (int i = 2; i <= n; ++i) {
        int type = lua_type(L, i);
        if (type != LUA_TSTRING && type != LUA_TNUMBER && type != LUA_TBOOLEAN)
            return luaL_error(L, "format arguments must be strings, numbers or booleans");
    }
    lua_pushvalue(L, lua_upvalueindex(1));
    lua_insert(L, 1);
    lua_call(L, n, 1);
    return 1;
}

// pairs snapshots keys only. It never exposes Lua's hash order or pointers.
int nextKey(lua_State* L) {
    lua_Integer i = lua_tointeger(L, lua_upvalueindex(3));
    for (;;) {
        if (lua_rawgeti(L, lua_upvalueindex(2), ++i) == LUA_TNIL) return 0;
        lua_pushvalue(L, -1);
        if (lua_gettable(L, lua_upvalueindex(1)) != LUA_TNIL) {
            lua_pushinteger(L, i);
            lua_replace(L, lua_upvalueindex(3));
            return 2;
        }
        lua_pop(L, 2);
    }
}

int traceback(lua_State* L) {
    const char* message = lua_type(L, 1) == LUA_TSTRING ? lua_tostring(L, 1) : "non-string Lua error";
    // Lua's short_src truncates long paths. Include the exact first Lua frame.
    lua_Debug info{};
    for (int level = 1; lua_getstack(L, level, &info); ++level) {
        lua_getinfo(L, "Sl", &info);
        if (info.source[0] == '@' && info.currentline > 0) {
            if (info.srclen >= LUA_IDSIZE)
                message = lua_pushfstring(L, "%s:%d: %s", info.source + 1, info.currentline, message);
            break;
        }
    }
    luaL_traceback(L, L, message, 1);
    return 1;
}
} // namespace

struct Script::Impl {
    Assets& data;
    script3d::Paths paths;
    script3d::Animations animations;
    script3d::Navigation navigation;
    SoundBank sounds;
    std::map<std::string,Sequence3D> sequences;
    size_t sequenceKeys=0;
    std::map<std::string,InputTrack> tracks;
    size_t inputSteps=0;
    std::string entry, folder;
    Json files = Json::object();
    std::map<std::string, int> modules;
    struct Hook { int ref; std::string location; };
    std::map<std::string, Hook, std::less<>> hooks;
    size_t used = 0, sourceBytes = 0, depth = 0;
    int ticks = 0, calls = 0, nodes = 0;
    size_t strings = 0;
    lua_State* L;
    Context* active = nullptr;
    bool loading = true, drawing = false;
    int environment = LUA_NOREF, current = LUA_NOREF, methods = LUA_NOREF;

    // Lua supplies a type tag instead of an old size for fresh allocations.
    static void* allocate(void* ud, void* ptr, size_t old, size_t n) noexcept {
        auto& vm = *static_cast<Impl*>(ud);
        if (!ptr) old = 0;
        if (n > 16 * MiB - vm.used + old) return nullptr;
        void* result = nullptr;
        if (!n) std::free(ptr);
        else if (!(result = std::realloc(ptr, n))) return nullptr;
        vm.used = vm.used - old + n;
        vmBytes = vmBytes - old + n;
        return result;
    }

    Impl(Assets& assets, const std::string& path)
        : data(assets), entry(path), folder(path.substr(0, path.rfind('/') + 1)),
          L(lua_newstate(allocate, this, 0x49665343u)) {
        if (!L) throw std::runtime_error("cannot allocate Lua state");
        ++vmCount;
    }
    ~Impl() { lua_close(L); --vmCount; }

    static Impl& owner(lua_State* state) {
        void* ud;
        lua_getallocf(state, &ud);
        return *static_cast<Impl*>(ud);
    }

    static void limit(lua_State* state, lua_Debug*) {
        if (--owner(state).ticks <= 0) luaL_error(state, "Lua instruction limit exceeded");
    }

    // Lua itself is compiled as C++. Never catch its internal non-std exceptions.
    template<int (Impl::*Method)()>
    static int guarded(lua_State* state) {
        try { return (owner(state).*Method)(); }
        catch (const std::exception& e) { return luaL_error(state, "%s", e.what()); }
    }

    void run(lua_CFunction body, const std::string& label) {
        ticks = loading ? 5000 : 1000;
        calls = 16384;
        nodes = 65536;
        strings = 2 * MiB;
        lua_sethook(L, limit, LUA_MASKCOUNT, 1000);
        lua_pushcfunction(L, traceback);
        lua_pushcfunction(L, body);
        int status = lua_pcall(L, 0, 0, 1);
        lua_sethook(L, nullptr, 0, 0);
        active = nullptr;
        std::string reason;
        if (status != LUA_OK) {
            if (status == LUA_ERRMEM) reason = "Lua memory limit exceeded";
            else if (lua_type(L, -1) == LUA_TSTRING) {
                auto text = stringAt(L, -1).substr(0, 8192);
                reason = std::string(text);
                // Truncated short_src or a binary error payload can contain
                // invalid bytes. Keep the location and traceback exportable.
                if (!validUtf8(text))
                    for (char& c : reason) if (static_cast<unsigned char>(c) >= 128) c = '?';
            } else reason = "Lua error";
        }
        lua_settop(L, 0);
        if (status != LUA_OK) throw std::runtime_error(label + ": " + reason);
    }

    void spend(size_t n) {
        check(n <= strings, "Lua bridge string budget exceeded");
        strings -= n;
    }

    std::string str(int i) {
        check(lua_type(L, i) == LUA_TSTRING, "expected a UTF-8 string");
        View value = stringAt(L, i);
        spend(value.size());
        check(validUtf8(value), "invalid UTF-8 string");
        return std::string(value);
    }

    double num(int i) {
        check(lua_type(L, i) == LUA_TNUMBER, "expected a number");
        double value = lua_tonumber(L, i);
        validNumber(value);
        return value;
    }

    float scalar(int i) { return float(num(i)); }
    int integer(int i) {
        const double n=num(i);
        check(std::abs(n)<=2147483647 && std::trunc(n)==n,"expected an integer");
        return int(n);
    }
    bool flag(int i,bool fallback=false) {
        if (lua_isnoneornil(L,i)) return fallback;
        check(lua_isboolean(L,i),"expected a boolean");
        return lua_toboolean(L,i)!=0;
    }
    Json optionalData(int i) { return lua_isnoneornil(L, i) ? Json::object() : json(i); }
    Json optionalData(int i, Json fallback) { return lua_isnoneornil(L, i) ? std::move(fallback) : json(i); }
    float scalar(int i, float fallback) { return lua_isnoneornil(L, i) ? fallback : scalar(i); }
    std::string str(int i, const char* fallback) { return lua_isnoneornil(L, i) ? fallback : str(i); }

    void valueBudget(int level) {
        check(level <= 32 && --nodes >= 0, "JSON nesting or value limit exceeded");
        luaL_checkstack(L, 8, "JSON conversion");
    }

    void pushJson(const Json& j, bool locked = false, int level = 0) {
        valueBudget(level);
        if (j.is_null()) lua_pushlightuserdata(L, &nullMarker);
        else if (j.is_boolean()) lua_pushboolean(L, j.get<bool>());
        else if (j.is_number()) {
            validNumber(j.get<double>());
            if (j.is_number_integer()) lua_pushinteger(L, j.get<lua_Integer>());
            else lua_pushnumber(L, j.get<double>());
        } else if (j.is_string()) {
            const auto& s = j.get_ref<const std::string&>();
            spend(s.size());
            check(validUtf8(s), "invalid UTF-8 in JSON");
            pushString(L, s);
        } else {
            check(j.size() <= size_t(nodes), "JSON value limit exceeded");
            if (j.is_array()) {
                lua_createtable(L, int(j.size()), 0);
                int i = 0;
                for (auto& child : j) {
                    pushJson(child, locked, level + 1);
                    lua_rawseti(L, -2, ++i);
                }
                luaL_setmetatable(L, arrayType);
            } else {
                check(j.is_object(), "expected JSON data");
                lua_createtable(L, 0, int(j.size()));
                for (auto& [key, child] : j.items()) {
                    spend(key.size());
                    check(validUtf8(key), "invalid UTF-8 in JSON key");
                    pushString(L, key);
                    pushJson(child, locked, level + 1);
                    lua_rawset(L, -3);
                }
            }
            if (locked) freeze(L);
        }
    }

    using Ancestors = std::vector<const void*>;
    Json json(int index, Ancestors& path) {
        valueBudget(int(path.size()));
        switch (lua_type(L, index)) {
            case LUA_TBOOLEAN: return lua_toboolean(L, index) != 0;
            case LUA_TNUMBER: {
                auto n = num(index);
                if (lua_isinteger(L, index)) return lua_tointeger(L, index);
                return n;
            }
            case LUA_TSTRING: return str(index);
            case LUA_TLIGHTUSERDATA:
                if (lua_touserdata(L, index) == &nullMarker) return nullptr;
                throw std::runtime_error("unknown JSON sentinel");
            case LUA_TTABLE: break;
            default: throw std::runtime_error("expected JSON data, got " +
                                              std::string(luaL_typename(L, index)));
        }
        pushBacking(L, index);
        int table = lua_gettop(L);
        auto ptr = lua_topointer(L, table);
        check(std::find(path.begin(), path.end(), ptr) == path.end(), "cyclic JSON table");
        path.push_back(ptr);
        bool array = taggedArray(table), object = false;
        // Do not trust #t on sparse tables or a native hash iteration order.
        int count = 0;
        lua_Integer largest = 0;
        lua_pushnil(L);
        while (lua_next(L, table)) {
            check(++count <= nodes, "JSON value limit exceeded");
            if (lua_isinteger(L, -2)) {
                auto key = lua_tointeger(L, -2);
                check(key >= 1, "expected JSON array indices starting at 1");
                array = true;
                largest = std::max(largest, key);
            } else {
                check(lua_type(L, -2) == LUA_TSTRING, "expected string or integer JSON key");
                object = true;
            }
            lua_pop(L, 1);
        }
        check(!array || !object, "mixed array and object keys in JSON table");
        check(!array || count == largest, "sparse JSON array");
        Json result;
        if (array) {
            result = Json::array();
            for (int i = 1; i <= count; ++i) {
                lua_rawgeti(L, table, i);
                result.push_back(json(-1, path));
                lua_pop(L, 1);
            }
        } else {
            result = Json::object();
            lua_pushnil(L);
            while (lua_next(L, table)) {
                auto key = str(-2);
                result[key] = json(-1, path);
                lua_pop(L, 1);
            }
        }
        path.pop_back();
        lua_pop(L, 1);
        return result;
    }

    Json json(int i) {
        Ancestors path;
        return json(i, path);
    }

    // Typed per-tick records avoid allocating a JSON tree. Share the ordinary
    // depth, value, string and numeric budgets, including ignored game fields.
    bool taggedArray(int index) {
        if (!lua_getmetatable(L, index))
            return false;
        luaL_getmetatable(L, arrayType);
        const bool array = lua_rawequal(L, -1, -2) != 0;
        lua_pop(L, 2);
        return array;
    }

    void record(int index, auto visit, int level = 0) {
        valueBudget(level);
        check(lua_istable(L, index), "expected a record");
        pushBacking(L, index);
        const int table = lua_gettop(L);
        check(!taggedArray(table), "expected a record, got an array");
        lua_pushnil(L);
        while (lua_next(L, table)) {
            check(lua_type(L, -2) == LUA_TSTRING, "expected record field names");
            const auto key = stringAt(L, -2);
            spend(key.size());
            check(validUtf8(key), "invalid UTF-8 string");
            if (visit(key)) {
                valueBudget(level + 1);
            } else {
                // Extension data is not interpreted, but still must be valid JSON.
                Ancestors path;
                if (lua_istable(L, -1)) {
                    path.reserve(level + 2);
                    path.resize(level + 1, lua_topointer(L, table));
                }
                json(-1, path);
            }
            lua_pop(L, 1);
        }
        lua_pop(L, 1);
    }

    void options(int index, auto visit) {
        if (lua_isnoneornil(L, index))
            return;
        record(index, [&](View key) {
            if (!visit(key))
                throw std::invalid_argument("unknown 3D option: " + std::string(key));
            return true;
        });
    }

    template <int N> glm::vec<N, float> tuple(int index, View message, int level = 1) {
        check(lua_istable(L, index), message);
        pushBacking(L, index);
        glm::vec<N, float> values{};
        int count = 0;
        lua_pushnil(L);
        while (lua_next(L, -2)) {
            valueBudget(level + 1);
            check(lua_isinteger(L, -2), message);
            const auto i = lua_tointeger(L, -2);
            check(i >= 1 && i <= N, message);
            values[int(i) - 1] = scalar(-1);
            ++count;
            lua_pop(L, 1);
        }
        lua_pop(L, 1);
        check(count == N, message);
        return values;
    }

    template <class T> std::vector<T> sequence(int index, int limit, auto read) {
        if (lua_isnoneornil(L, index))
            return {};
        valueBudget(0);
        check(lua_istable(L, index), "expected a record array");
        pushBacking(L, index);
        const int table = lua_gettop(L);
        int count = 0;
        lua_Integer largest = 0;
        lua_pushnil(L);
        while (lua_next(L, table)) {
            check(lua_isinteger(L, -2) && lua_tointeger(L, -2) >= 1, "expected an array starting at 1");
            check(++count <= limit && count <= nodes, "record array size limit exceeded");
            largest = std::max(largest, lua_tointeger(L, -2));
            lua_pop(L, 1);
        }
        check(count == largest, "sparse record array");
        std::vector<T> result(count);
        for (int i = 0; i < count; ++i) {
            lua_rawgeti(L, table, i + 1);
            read(result[i]);
            lua_pop(L, 1);
        }
        lua_pop(L, 1);
        return result;
    }
    Vec3 position(int index) {
        valueBudget(0);
        return tuple<3>(index, "expected a 3D point", 0);
    }
    Vec3 point(int level = 1) { return tuple<3>(-1, "expected a 3D point", level); }
    Vec4 rotation() { return tuple<4>(-1, "expected supportRotation {x,y,z,w}"); }
    uint64_t natural(View field, uint64_t limit) {
        if (!lua_isinteger(L, -1) || uint64_t(lua_tointeger(L, -1)) > limit)
            throw std::invalid_argument(std::string(field) + " requires an integer in 0.." + std::to_string(limit));
        validNumber(lua_tonumber(L, -1));
        return uint64_t(lua_tointeger(L, -1));
    }

    void beginRecord(int slots) {
        valueBudget(0);
        lua_createtable(L, 0, slots);
    }
    int records(const auto& values, auto write) {
        valueBudget(0);
        check(values.size() <= size_t(nodes), "record array size limit exceeded");
        lua_createtable(L, int(values.size()), 0);
        int index = 0;
        for (const auto& value : values) {
            write(value);
            lua_rawseti(L, -2, ++index);
        }
        luaL_setmetatable(L, arrayType);
        return 1;
    }
    void writeValue(bool value) { lua_pushboolean(L, value); }
    void writeValue(int value) { lua_pushinteger(L, value); }
    void writeValue(uint64_t value) {
        validNumber(double(value));
        lua_pushinteger(L, lua_Integer(value));
    }
    void writeValue(float value) {
        validNumber(value);
        lua_pushnumber(L, value);
    }
    void writeValue(View value) {
        spend(value.size());
        check(validUtf8(value), "invalid UTF-8 in JSON");
        pushString(L, value);
    }
    template <int N> void writeValue(glm::vec<N, float> value) {
        lua_createtable(L, N, 0);
        for (int i = 0; i < N; ++i) {
            valueBudget(2);
            writeValue(value[i]);
            lua_rawseti(L, -2, i + 1);
        }
        luaL_setmetatable(L, arrayType);
    }
    void writeValue(const std::vector<std::string>& names) {
        lua_createtable(L, int(names.size()), 0);
        int i = 0;
        for (const auto& name : names) {
            valueBudget(2);
            writeValue(View(name));
            lua_rawseti(L, -2, ++i);
        }
        luaL_setmetatable(L, arrayType);
    }
    void put(View key, const auto& value) {
        spend(key.size());
        valueBudget(1);
        pushString(L, key);
        writeValue(value);
        lua_rawset(L, -3);
    }
    void append(const Json& extra) {
        for (const auto& [key, value] : extra.items()) {
            spend(key.size());
            pushString(L, key);
            pushJson(value, false, 1);
            lua_rawset(L, -3);
        }
    }

    int pairs() {
        luaL_checktype(L, 1, LUA_TTABLE);
        pushBacking(L, 1);
        std::vector<std::string> names;
        std::vector<lua_Integer> numbers;
        lua_pushnil(L);
        while (lua_next(L, -2)) {
            check(--nodes >= 0, "pairs key limit exceeded");
            if (lua_isinteger(L, -2)) numbers.push_back(lua_tointeger(L, -2));
            else names.push_back(str(-2));
            lua_pop(L, 1);
        }
        std::sort(names.begin(), names.end());
        std::sort(numbers.begin(), numbers.end());
        lua_createtable(L, int(names.size() + numbers.size()), 0);
        int i = 0;
        for (auto key : numbers) {
            lua_pushinteger(L, key);
            lua_rawseti(L, -2, ++i);
        }
        for (auto& key : names) {
            pushString(L, key);
            lua_rawseti(L, -2, ++i);
        }
        lua_pushinteger(L, 0);
        lua_pushcclosure(L, nextKey, 3);
        return 1;
    }

    void library(const char* name, lua_CFunction opener,
                 std::initializer_list<const char*> excluded) {
        luaL_requiref(L, name, opener, 0);
        for (auto key : excluded) {
            lua_pushnil(L);
            lua_setfield(L, -2, key);
        }
        if (View(name) == "string") {
            lua_getfield(L, -1, "format");
            lua_pushcclosure(L, format, 1);
            lua_setfield(L, -2, "format");
        }
        freeze(L);
        lua_setfield(L, -2, name);
    }

    void sandbox() {
        luaL_newmetatable(L, arrayType);
        lua_pop(L, 1);
        luaL_requiref(L, LUA_GNAME, luaopen_base, 0);
        lua_pop(L, 1);
        lua_newtable(L);
        for (auto key : {"assert", "error", "ipairs", "select", "tonumber", "type"}) {
            lua_getglobal(L, key);
            lua_setfield(L, -2, key);
        }
        lua_pushcfunction(L, asString);
        lua_setfield(L, -2, "tostring");
        lua_pushcfunction(L, guarded<&Impl::pairs>);
        lua_setfield(L, -2, "pairs");
        lua_pushcfunction(L, guarded<&Impl::requireModule>);
        lua_setfield(L, -2, "require");
        library("math", luaopen_math, {"random", "randomseed"});
        library("table", luaopen_table, {"move", "sort"});
        library("string", luaopen_string, {"dump", "gmatch", "gsub", "match", "find",
                                          "pack", "packsize", "unpack"});
        library("utf8", luaopen_utf8, {});
        freeze(L);
        environment = luaL_ref(L, LUA_REGISTRYINDEX);
    }

    int requireModule() {
        check(loading, "require is available only while loading the script");
        auto name = str(1);
        check(!name.empty() && name.size() <= 200 && !name.ends_with('.'), "invalid Lua module name");
        for (char& c : name) {
            if (c == '.') c = '/';
            else check((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                       (c >= '0' && c <= '9') || c == '_', "invalid Lua module name");
        }
        return module(folder + name + ".lua");
    }

    int module(const std::string& file) {
        validPath(file, "assets/scripts/");
        auto [it, inserted] = modules.emplace(file, LUA_NOREF);
        if (!inserted) {
            check(it->second != LUA_NOREF, "cyclic require: " + file);
            lua_rawgeti(L, LUA_REGISTRYINDEX, it->second);
            return 1;
        }
        check(++depth <= 32 && modules.size() <= 2048, "Lua dependency limit exceeded: " + file);
        const auto& bytes = data.bytes(file);
        check(!bytes.empty() && bytes.size() <= MiB, file + ":1: empty or oversized Lua source");
        View source(reinterpret_cast<const char*>(bytes.data()), bytes.size());
        if (!files.contains(file)) {
            sourceBytes += source.size();
            check(sourceBytes <= 8 * MiB, "Lua sources exceed 8 MiB");
            check(validUtf8(source), file + ":1: invalid UTF-8 in Lua source");
            files[file] = sha256(source);
        }
        if (source.starts_with("\xef\xbb\xbf")) source.remove_prefix(3);
        auto chunk = "@" + file;
        if (luaL_loadbufferx(L, source.data(), source.size(), chunk.c_str(), "t") != LUA_OK) {
            lua_pushfstring(L, "%s: %s", file.c_str(), lua_tostring(L, -1));
            return lua_error(L);
        }
        lua_rawgeti(L, LUA_REGISTRYINDEX, environment);
        lua_setupvalue(L, -2, 1);
        lua_call(L, 0, 1);
        check(!lua_isnil(L, -1), file + ":1: Lua module must return a value");
        lua_pushvalue(L, -1);
        it->second = luaL_ref(L, LUA_REGISTRYINDEX);
        --depth;
        return 1;
    }

    void loadHooks(bool render) {
        module(entry);
        check(lua_istable(L, -1), "entry must return a Lua hook table");
        lua_pushnil(L);
        while (lua_next(L, -2)) {
            auto name = str(-2);
            check(name == "start" || name == "update" || name == "afterPhysics" ||
                  name == "draw" || name == "stop", "unknown Lua hook: " + name);
            check(lua_isfunction(L, -1) && !lua_iscfunction(L, -1), "expected Lua function: " + name);
            if (!render || name == "draw") {
                lua_Debug info{};
                lua_pushvalue(L, -1);
                lua_getinfo(L, ">S", &info);
                auto label = std::string(info.source + 1) + ":" + std::to_string(info.linedefined);
                if (render) luaL_unref(L, LUA_REGISTRYINDEX, hooks.at(name).ref);
                lua_pushvalue(L, -1);
                hooks[name] = {luaL_ref(L, LUA_REGISTRYINDEX), std::move(label)};
            }
            lua_pop(L, 1);
        }
        lua_pop(L, 1);
        for (auto& [_, ref] : modules) luaL_unref(L, LUA_REGISTRYINDEX, ref);
        modules.clear();
    }

    int bootstrap() {
        validPath(entry, "assets/scripts/");
        check(entry.ends_with(".lua") && validUtf8(entry), "invalid Lua entry path");
        sandbox();
        loadHooks(false);
        check(hooks.contains("update"), "entry must provide update(ctx, dt)");
        // Recreate the draw closure and its dependencies once. Its captured
        // locals can never become a hidden communication channel to update.
        if (hooks.contains("draw")) loadHooks(true);
        loading = false;
        return 0;
    }

    static Json vector(Vec3 p) { return Json::array({p.x, p.y, p.z}); }
    static Json vector(Vec2 p) { return Json::array({p.x, p.y}); }

    int snapshot(const Entity* e) {
        if (!e) { lua_pushnil(L); return 1; }
        Json j{{"id", e->id}, {"parent", e->parent}, {"visible", e->visible},
               {"position", vector(e->position)}, {"rotation", vector(e->rotation)},
               {"scale", vector(e->scale)}, {"properties", e->properties}};
        if (!e->parentNode.empty())
            j["parentNode"] = e->parentNode;
        if (e->body2d) j["velocity"] = vector(e->body2d->velocity);
        if (e->body3d) {
            j["velocity"] = vector(e->body3d->velocity);
            j["angularVelocity"] = vector(e->body3d->angularVelocity);
        }
        if (e->sprite) {
            const auto& s = *e->sprite;
            j["texture"] = s.texture;
            j["flipX"] = s.flipX;
            j["flipY"] = s.flipY;
            j["flash"] = s.flash;
            j["frame"] = s.frame;
            j["size"] = vector(s.size);
        }
        if (e->mesh) {
            const auto& m = *e->mesh;
            j["texture"] = m.texture;
            j["model"] = m.model;
            if (!m.nodes.empty())
                j["nodes"] = m.nodes.values();
            j["emissive"] = m.emissive;
            j["animation"] = m.animation;
            j["time"] = m.time;
            j["speed"] = m.speed;
            j["loop"] = m.loop;
            j["blendAnimation"] = m.blendAnimation;
            j["blendTime"] = m.blendTime;
            j["blendWeight"] = m.blendWeight;
            if (!m.layers.empty()) {
                auto& list=j["layers"]=Json::array();
                for (const auto& layer:m.layers) list.push_back(scene::snapshot(layer));
            }
            if (!m.constraints.empty()) {
                auto& list=j["constraints"]=Json::array();
                for (const auto& control:m.constraints) list.push_back(scene::snapshot(control));
            }
            if (!m.morphs.empty()) {
                auto& list=j["morphs"]=Json::array();
                for (const auto& value:m.morphs) list.push_back(scene::snapshot(value));
            }
        }
        if (e->sprite || e->mesh) {
            Color c = e->mesh ? e->mesh->color : e->sprite->color;
            j["color"] = Json::array({c.r, c.g, c.b, c.a});
        }
        pushJson(j);
        return 1;
    }

    static Vec3 xyz(const Json& value, bool allowXY, float z = 0) {
        check(value.is_array() && (value.size() == 3 || (allowXY && value.size() == 2)),
              allowXY ? "expected {x,y} or {x,y,z}" : "expected {x,y,z}");
        return {value.at(0).get<float>(), value.at(1).get<float>(),
                value.size() == 3 ? value.at(2).get<float>() : z};
    }

    static void set(Entity& entity, const Json& patch) {
        check(patch.is_object(), "ctx.set expects an object");
        Entity e = entity;
        for (auto& [key, v] : patch.items()) {
            if (key == "position") e.position = xyz(v, true, e.position.z);
            else if (key == "rotation") e.rotation = xyz(v, false);
            else if (key == "scale") e.scale = xyz(v, false);
            else if (key == "visible") e.visible = v.get<bool>();
            else if (key == "properties" && v.is_object()) e.properties = v;
            else if (key == "velocity" && e.body2d) {
                check(v.size() == 2, "expected 2D velocity");
                e.body2d->velocity = Vec2(xyz(v, true));
            } else if (key == "velocity" && e.body3d) e.body3d->velocity = xyz(v, false);
            else if (key == "angularVelocity" && e.body3d) {
                const auto spin = xyz(v, false);
                check((!e.body3d->lockRotation && e.body3d->type != "static") || spin == Vec3(0),
                      "angular velocity requires a non-static body with lockRotation=false");
                e.body3d->angularVelocity = spin;
            } else if (key == "flipX" && e.sprite)
                e.sprite->flipX = v.get<bool>();
            else if (key == "flipY" && e.sprite) e.sprite->flipY = v.get<bool>();
            else if (key == "flash" && e.sprite) {
                check(v.is_number() && v>=0 && v<=1, "sprite flash must be in [0,1]");
                e.sprite->flash=v.get<float>();
            }
            else if (key == "frame" && e.sprite) {
                check(v.is_number_integer() && v.get<double>() >= 0 &&
                      v.get<double>() < e.sprite->frames, "invalid sprite frame");
                e.sprite->frame = v.get<int>();
            } else if (key == "emissive" && e.mesh) e.mesh->emissive = v.get<float>();
            else if (key == "color" && (e.sprite || e.mesh)) {
                auto color = hex(v.get_ref<const std::string&>());
                if (e.sprite) e.sprite->color = color;
                if (e.mesh) e.mesh->color = color;
            } else throw std::runtime_error("unsupported field '" + key + "' for entity '" + e.id + "'");
        }
        entity = std::move(e);
    }

    std::string resource(int i, View root, std::initializer_list<View> extensions) {
        std::string path = str(i);
        validPath(path, root);
        auto suffix = assetExtension(path);
        if (std::find(extensions.begin(), extensions.end(), suffix) == extensions.end())
            throw std::runtime_error("unsupported resource type: " + path);
        return path;
    }

    std::string audioFile(int i) { return resource(i,"assets/",{".wav",".ogg"}); }
    static AudioBus audioBus(View name) {
        if (name=="effects") return AudioBus::Effects;
        if (name=="music") return AudioBus::Music;
        if (name=="dialogue") return AudioBus::Dialogue;
        if (name=="ui") return AudioBus::UI;
        throw std::invalid_argument("expected effects, music, dialogue or ui for the audio bus");
    }
    AudioMix audioMix(int i,AudioBus fallback=AudioBus::Effects) {
        AudioMix mix{fallback};
        if (!lua_isnoneornil(L,i)) {
            const auto opts=json(i);
            check(opts.is_object(),"expected an audio mix table");
            for (const auto& [k,v]:opts.items()) {
                if (k=="bus") mix.bus=audioBus(v.get<std::string>());
                else if (k=="send") mix.send=v.get<float>();
                else if (k=="occlusion") mix.occlusion=v.get<float>();
                else if (k=="dry") mix.dry=v.get<float>();
                else throw std::invalid_argument("unknown audio mix field: "+k);
            }
        }
        return mix;
    }
    Reverb room(int i) {
        Reverb r;
        const auto opts=json(i);
        check(opts.is_object(),"expected a reverb table");
        for (const auto& [k,v]:opts.items()) {
            if (k=="gain") r.gain=v.get<float>();
            else if (k=="decay") r.decay=v.get<float>();
            else if (k=="hfRatio") r.hfRatio=v.get<float>();
            else if (k=="preDelay") r.preDelay=v.get<float>();
            else throw std::invalid_argument("unknown reverb field: "+k);
        }
        return r;
    }
    Rect rect(int i) { return {scalar(i), scalar(i+1), scalar(i+2), scalar(i+3)}; }
    int boolean(bool value) { lua_pushboolean(L, value); return 1; }
    int result(const Json& value) { pushJson(value); return 1; }
    int nullable(const Json& value) {
        if (value.is_null()) { lua_pushnil(L); return 1; }
        return result(value);
    }

    int api() {
        check(active && --calls >= 0, "Lua API call limit exceeded");
        auto& c = *active;
        auto& input = c.input;
        View op = stringAt(L, lua_upvalueindex(1));
        if (op == "held") return boolean(input.held(str(1)));
        if (op == "pressed") return boolean(input.pressed(str(1)));
        if (op == "released") return boolean(input.released(str(1)));
        if (op == "gamepad") return result(input.gamepad(lua_isnoneornil(L,1)?1u:unsigned(integer(1))).toJson());
        if (op=="inputTrack") {
            check(!drawing,"inputTrack is unavailable in draw");
            const auto name=str(1);
            check(!name.empty() && name.size()<=256,"expected an input track name of 1..256 bytes");
            const auto commands = json(2);
            const auto found=tracks.find(name);
            const auto count =
                inputSteps - (found == tracks.end() ? 0 : found->second.size()) + InputTrack::commandCount(commands);
            check(count<=8192,"Lua input tracks exceed 8192 steps");
            auto stored = tracks.insert_or_assign(name, InputTrack(commands));
            inputSteps=count;
            return result(stored.first->second.duration());
        }
        if (op=="playInput") {
            check(!drawing,"playInput is unavailable in draw");
            const auto found=tracks.find(str(1));
            check(found!=tracks.end(),"unknown input track");
            auto& track=found->second;
            if (lua_isnoneornil(L,2)) track.step();
            else track.seek(unsigned(integer(2)));
            return result(track.snapshot());
        }
        if (op == "menu") {
            check(!drawing,"menu input is unavailable in draw");
            return result(script2d::menu(input,optionalData(1,nullptr),json(2)));
        }
        if (op == "clicked") return boolean(input.mousePressedIn(rect(1), str(5, "LEFT")));
        if (op == "mouseHeld") return boolean(input.mouseHeld(str(1, "LEFT")));
        if (op == "mousePressed") return boolean(input.mousePressed(str(1, "LEFT")));
        if (op == "mousePresses") {
            const auto button = str(1, "");
            Json points = Json::array();
            for (const auto& press : input.mousePresses())
                if (button.empty() || button == press.button)
                    points.push_back({{"button", press.button}, {"x", press.position.x}, {"y", press.position.y}});
            return result(points);
        }
        if (op == "mouseReleased") return boolean(input.mouseReleased(str(1, "LEFT")));
        if (op == "mouseDelta") return result(vector(input.delta));
        if (op == "drag") return result(vector(input.drag(str(1, "LEFT"))));
        if (op == "touching") return boolean(c.touching(str(1), str(2)));
        if (op == "joint3D") {
            const auto id = str(1);
            const auto& joints = c.world.joints3D();
            if (!lua_isnoneornil(L, 2)) {
                check(!drawing, "joint writes are unavailable in draw");
                auto patch = json(2);
                if (patch == false)
                    c.world.setJoint3D(id, {});
                else {
                    check(patch.is_object(), "expected joint patch or false");
                    auto value = joints.contains(id) ? joints.at(id).toJson() : Json::object();
                    for (const char* field : {"limits", "motor", "axis"})
                        if (patch.contains(field) && patch.at(field) == false)
                            patch[field] = nullptr;
                    value.merge_patch(patch);
                    c.world.setJoint3D(id, Joint3D::fromJson(value));
                }
            }
            return nullable(joints.contains(id) ? joints.at(id).toJson(true) : Json(nullptr));
        }
        if (op == "contacts3D") {
            const auto name = str(1, "");
            auto pairs = Json::array();
            for (const auto& pair : c.contacts)
                if (pair.spatial && (name.empty() || pair.a == name || pair.b == name))
                    pairs.push_back(pair.toJson());
            return result(pairs);
        }
        if (op == "force3D" || op == "impulse3D" || op == "torque3D" || op == "angularImpulse3D") {
            check(!drawing, "physics loads are unavailable in draw");
            const auto name = str(1);
            const auto value = xyz(json(2), false);
            if (op == "force3D" || op == "impulse3D") {
                std::optional<Vec3> point;
                if (!lua_isnoneornil(L, 3))
                    point = xyz(json(3), false);
                if (op == "force3D")
                    c.world.force3D(name, value, point);
                else
                    c.world.impulse3D(name, value, point);
            } else if (op == "torque3D")
                c.world.torque3D(name, value);
            else
                c.world.angularImpulse3D(name, value);
            return 0;
        }
        if (op == "entity") return snapshot(c.world.find(str(1)));
        if (op == "animationGraph3D" || op == "motionMatch3D") {
            const bool matching = op == "motionMatch3D";
            auto& actor = c.world.get(str(1));
            check(actor.mesh.has_value(),
                  matching ? "motionMatch3D requires a mesh" : "animationGraph3D requires a mesh");
            if (lua_gettop(L) == 1)
                return nullable(matching ? script3d::Animations::inspectMatch(*actor.mesh)
                                         : script3d::Animations::inspect(*actor.mesh));
            check(!drawing, matching ? "motionMatch3D writes are unavailable in draw"
                                     : "animationGraph3D writes are unavailable in draw");
            if (lua_isboolean(L, 2) && !lua_toboolean(L, 2)) {
                if (matching)
                    MotionMatching3D::reset(*actor.mesh);
                else if (!MotionMatching3D::inspect(*actor.mesh))
                    AnimationGraph3D::reset(*actor.mesh);
                return 0;
            }
            const auto operation = matching ? &script3d::Animations::match : &script3d::Animations::graph;
            const auto value = (animations.*operation)(c, actor, resource(2, "assets/", {".json"}), optionalData(3),
                                                       optionalData(4, 1. / 60));
            return value.is_null() ? 0 : result(value);
        }
        if (op=="worldPoint" || op=="localPoint") {
            const auto id=str(1);
            const auto p=xyz(json(2),false);
            return result(vector(op=="worldPoint"?c.world.worldPoint(id,p):c.world.localPoint(id,p)));
        }
        if (op == "cloth3D") {
            if (lua_isnoneornil(L, 2))
                return result(c.cloth3D(str(1)));
            return result(c.cloth3D(str(1), size_t(integer(2))));
        }
        if (op == "nodeVisible3D")
            return boolean(c.nodeVisible3D(str(1), str(2)));
        if (op == "nodes3D") {
            const auto id = str(1);
            const auto& actor = c.world.get(id);
            check(actor.mesh && !actor.mesh->model.starts_with("@"), "nodes3D requires a glTF mesh");
            if (lua_isnoneornil(L, 2))
                return result(actor.mesh->nodes.values());
            check(!drawing, "node selection writes are unavailable in draw");
            const auto rules = json(2);
            check(rules.is_object(), "nodes3D expects a table of node names and booleans");
            c.nodes3D(id, NodeRules3D(rules.get<NodeRules3D::Values>()));
            return 0;
        }
        if (op=="morph3D") {
            const auto id=str(1), node=str(2), target=str(3);
            if (lua_isnoneornil(L,4)) return result(c.morph3D(id,node,target));
            check(!drawing,"morph writes are unavailable in draw");
            auto& e=c.world.get(id);
            check(e.mesh.has_value(),"morph3D requires a mesh");
            if (lua_isboolean(L,4) && !lua_toboolean(L,4)) e.mesh->morph3D(node,target,std::nullopt);
            else e.mesh->morph3D(node,target,scalar(4));
            return 0;
        }
        if (op=="layer3D" || op=="constraint3D") {
            check(!drawing || lua_isnoneornil(L,3),"pose writes are unavailable in draw");
            auto& e=c.world.get(str(1));
            check(e.mesh && !e.mesh->model.starts_with("@"),"pose controls require a glTF mesh");
            const int slot=integer(2);
            check(slot>=1 && slot<=(op=="layer3D"?AnimationLayer3D::limit:16),"invalid animation slot");
            const auto i=size_t(slot-1);
            const auto edit=[&]<class T>(std::vector<T>& list) {
                if (lua_isnoneornil(L,3))
                    return nullable(i>=list.size()?Json(nullptr):scene::snapshot(list[i]));
                if (lua_isboolean(L,3) && !lua_toboolean(L,3)) {
                    if (i<list.size()) list.erase(list.begin()+i);
                    return 0;
                }
                check(i<=list.size(),"pose slots are ordered, append without gaps");
                auto value=i<list.size()?list[i]:T{};
                auto patch=json(3);
                if (patch.contains("exclude") && patch["exclude"].is_object() && patch["exclude"].empty())
                    patch["exclude"]=Json::array();
                scene::patch(value,patch);
                if constexpr (std::is_same_v<T,AnimationLayer3D>) {
                    if (i<list.size() && list[i].animation!=value.animation && !patch.contains("time")) value.time=0;
                }
                if (i==list.size()) list.push_back(value);
                else list[i]=value;
                return result(scene::snapshot(value));
            };
            return op=="layer3D"?edit(e.mesh->layers):edit(e.mesh->constraints);
        }
        if (op=="material3D") {
            check(!drawing || lua_isnoneornil(L,3),"component writes are unavailable in draw");
            auto& e=c.world.get(str(1));
            check(e.mesh.has_value(),"material3D requires a mesh");
            const std::string slot=str(2);
            check(!slot.empty(),"missing material name");
            auto& slots=e.mesh->materials;
            auto it=slots.find(slot);
            if (lua_isnoneornil(L,3))
                return nullable(it==slots.end()?Json(nullptr):scene::snapshot(it->second));
            if (lua_isboolean(L,3) && !lua_toboolean(L,3)) {
                slots.erase(slot);
                return 0;
            }
            auto s=it==slots.end()?Material3D{}:it->second;
            const auto changes = json(3);
            if (changes.contains("source")) {
                scene::MaterialLibrary library([&](const std::string& file) { return c.readJson(file); });
                library.apply(s, changes);
            } else
                scene::patch(s, changes);
            slots[slot]=s;
            return result(scene::snapshot(s));
        }
        if (op=="acousticInfo") return result(c.acousticInfo());
        if (op=="emitter3D" || op=="acousticZone") {
            check(!drawing || lua_isnoneornil(L,2),"component writes are unavailable in draw");
            const auto id=str(1);
            c.world.get(id);
            const auto component=[&](const auto& entries,auto setter) {
                const auto it=entries.find(id);
                if (lua_isnoneornil(L,2))
                    return nullable(it==entries.end()?Json(nullptr):scene::snapshot(it->second));
                if (lua_isboolean(L,2) && !lua_toboolean(L,2)) {
                    (c.world.*setter)(id,std::nullopt);
                    return 0;
                }
                auto value=it==entries.end()?typename std::decay_t<decltype(entries)>::mapped_type{}:it->second;
                scene::patch(value,json(2));
                (c.world.*setter)(id,value);
                return result(scene::snapshot(value));
            };
            return op=="emitter3D" ? component(c.world.emitters3D(),&World::setEmitter3D)
                                   : component(c.world.acousticZones(),&World::setAcousticZone);
        }
        if (op == "particles3D") {
            check(!drawing || lua_isnoneornil(L, 3), "particle field writes are unavailable in draw");
            return nullable(script3d::particles(c.world.get(str(1)), str(2), optionalData(3, nullptr)));
        }
        if (op == "camera3D" || op == "environment" || op == "ocean" || op == "light3D" || op == "probe3D" ||
            op == "decal3D") {
            const int arg = (op == "light3D" || op == "probe3D" || op == "decal3D") ? 2 : 1;
            check(!drawing || lua_isnoneornil(L,arg),"component writes are unavailable in draw");
            const auto patch=optionalData(arg,nullptr);
            if (op == "camera3D")
                return result(script3d::camera(c, patch, optionalData(2, nullptr), optionalData(3, nullptr)));
            if (op=="environment") return result(script3d::environment(c.world,patch));
            if (op=="ocean") return nullable(script3d::ocean(c.world,patch));
            if (op=="probe3D") return nullable(script3d::probe(c.world.get(str(1)),patch));
            if (op == "decal3D")
                return nullable(script3d::decal(c.world.get(str(1)), patch));
            return nullable(script3d::light(c.world.get(str(1)),patch));
        }
        if (op == "socket") {
            const auto transform = c.socket(str(1), str(2));
            beginRecord(4);
            put("position", Vec3(transform[3]));
            put("x", Vec3(transform[0]));
            put("y", Vec3(transform[1]));
            put("z", Vec3(transform[2]));
            return 1;
        }
        if (op == "windAt")
            return result(vector(c.world.environment.windAt({scalar(1), scalar(2)}, c.worldTime)));
        if (op == "plantPoint3D")
            return result(vector(c.world.foliage.point(c.world.environment, position(1), position(2), c.worldTime,
                                                       scalar(3))));
        if (op == "brush3D") {
            check(!drawing, "foliage contacts are unavailable in draw");
            c.world.foliage.brush(position(1), position(2), c.worldTime, scalar(3, .84f), scalar(4, .42f));
            return 0;
        }
        if (op == "ripple3D") {
            check(!drawing, "water impulses are unavailable in draw");
            if (!c.world.ocean)
                return boolean(false);
            c.world.ocean->ripple({scalar(1), scalar(2)}, c.worldTime, scalar(3, .018f), scalar(4, 1.4f));
            return boolean(true);
        }
        if (op == "buoyancy3D")
            return nullable(script3d::buoyancy(c, json(1), json(2)));
        if (op=="waterAt") {
            if (!c.world.ocean) return nullable(nullptr);
            const auto s=c.world.ocean->sample({scalar(1),scalar(2)},c.worldTime,scalar(3,0));
            return result({{"height", s.height},
                           {"verticalSpeed", s.verticalSpeed},
                           {"normal", vector(s.normal)},
                           {"pool", s.pool}});
        }
        if (op=="cameraRay") return result(script3d::ray(c,{scalar(1),scalar(2)}));
        if (op == "pointerRay3D") {
            const auto ray = pointerRay3D(c, {scalar(1), scalar(2)});
            if (!ray)
                return nullable(nullptr);
            return result(
                {{"origin", vector(ray->origin)}, {"direction", vector(ray->direction)}, {"distance", ray->distance}});
        }
        if (op == "hitSphere3D") {
            const auto value = json(1);
            check(value.contains("distance") && value.contains("origin") && value.contains("direction"),
                  "hitSphere3D expects a visible segment from pointerRay3D");
            const PointerRay3D ray{{xyz(value.at("origin"), false), xyz(value.at("direction"), false)},
                                   value.at("distance").get<float>()};
            const auto hit = ray.hitSphere(xyz(json(2), false), scalar(3));
            return hit ? result(*hit) : nullable(nullptr);
        }
        if (op=="soundOcclusion") {
            const int mask=lua_isnoneornil(L,6)?65535:integer(6);
            check(mask>=0 && mask<=65535,"expected a 16-bit collision mask");
            return result(c.soundOcclusion({scalar(1),scalar(2),scalar(3)},scalar(4,.28f),str(5,""),uint16_t(mask)));
        }
        if (op=="raycast") {
            const int mask=lua_isnoneornil(L,5)?65535:integer(5);
            check(mask>=0 && mask<=65535,"expected a 16-bit collision mask");
            return nullable(script3d::raycast(c,xyz(json(1),false),xyz(json(2),false),
                                              scalar(3),str(4,""),uint16_t(mask)));
        }
        if (op=="sweep3D" || op=="sweepAll3D")
            return nullable(script3d::sweep(c,json(1),xyz(json(2),false),optionalData(3),op=="sweepAll3D"));
        if (op=="trace3D" || op=="traceAll3D") {
            const auto end=json(2);
            return nullable(script3d::sweep(c,json(1),Vec3(0),optionalData(3),op=="traceAll3D",&end));
        }
        if (op=="contact3D")
            return nullable(script3d::contact(json(1),json(2),json(3),lua_isnoneornil(L,4)?Json(nullptr):json(4)));
        if (op=="overlap3D") return result(script3d::sweep(c,json(1),Vec3(0),optionalData(2),true));
        if (op == "character3D")
            return script3d::character(*this, c);
        if (op=="footing3D") return result(script3d::footing(c,str(1),json(2),optionalData(3)));
        if (op == "footContact3D")
            return nullable(script3d::footContact(c, str(1), json(2), optionalData(3)));
        if (op == "contactFit3D")
            return result(script3d::contactFit(c, str(1), json(2), optionalData(3)));
        if (op == "contactPair3D")
            return result(script3d::contactPair(c, json(1), json(2), optionalData(3)));
        if (op == "contactApproach3D") {
            const auto mover = json(1), target = json(2);
            for (const auto* role : {&mover, &target}) {
                if (!role->contains("motion"))
                    continue;
                const auto& path = role->at("motion").get_ref<const std::string&>();
                validPath(path, "assets/");
                check(assetExtension(path) == ".json", "contactApproach3D motion must be a JSON asset");
            }
            return result(animations.approach(c, mover, target, optionalData(3)));
        }
        if (op == "reaction3D")
            return result(script3d::reaction(c, str(1), json(2), optionalData(3)));
        if (op=="cameraBoom")
            return result(script3d::cameraBoom(c,xyz(json(1),false),xyz(json(2),false),optionalData(3)));
        if (op=="along3D") return result(script3d::frame(paths.get(str(1)).at(num(2),flag(3)),scalar(4,0)));
        if (op=="look3D") return result(script3d::frame(Frame3D::look(xyz(json(1),false),xyz(json(2),false),
            lua_isnoneornil(L,3)?Vec3(0,1,0):xyz(json(3),false)),scalar(4,0)));
        if (op=="nearest3D") {
            const auto& path=paths.get(str(1));
            const auto distance=path.closest(xyz(json(2),false),lua_isnoneornil(L,3)?0:num(3),
                                             lua_isnoneornil(L,4)?path.length():num(4));
            lua_pushnumber(L,distance);
            return 1;
        }
        if (op == "project") return result(vector(c.project({scalar(1), scalar(2), scalar(3)})));
        if (op == "worldToScreen") return result(vector(c.worldToScreen({scalar(1), scalar(2)})));
        if (op == "screenToWorld") return result(vector(c.screenToWorld({scalar(1), scalar(2)})));
        if (op == "array") return result(Json::array());
        if (op == "arrival") return result(c.arrival());

        if (op == "image" || op == "rect" || op == "text" || op == "sprite" || op == "glow" || op == "light2D" ||
            op == "gradient" || op == "arc" || op == "line") {
            check(drawing, "UI commands are only available in draw");
            if (op == "sprite") {
                auto path = resource(1, "assets/", {".png", ".jpg", ".jpeg"});
                c.ui.sprite(path,rect(2),integer(6),integer(7),integer(8),flag(9),
                            hex(str(10,"#ffffff"),scalar(11,1)),scalar(12,0),flag(13),scalar(14,0));
            } else if (op == "image") {
                auto path = resource(1, "assets/", {".png", ".jpg", ".jpeg"});
                Rect uv{0,0,1,1};
                if (!lua_isnoneornil(L,9)) {
                    const auto v=json(9);
                    check(v.is_array() && v.size()==4,"expected UV {u,v,w,h}");
                    uv={v.at(0).get<float>(),v.at(1).get<float>(),v.at(2).get<float>(),v.at(3).get<float>()};
                }
                c.ui.image(path, rect(2), hex(str(6, "#ffffff"), scalar(8, 1)), scalar(7, 0),uv,scalar(10,0));
            } else if (op == "light2D") script2d::lights(c.ui,hex(str(1),scalar(3,1)),json(2));
            else if (op == "glow") c.ui.glow(rect(1),hex(str(5),scalar(6,1)));
            else if (op == "rect") c.ui.rect(rect(1), hex(str(5), scalar(7, 1)), scalar(6, 0));
            else if (op == "gradient") c.ui.gradient(rect(1),hex(str(5)),hex(str(6)),flag(7),scalar(8,0));
            else if (op == "line") c.ui.line({scalar(1),scalar(2)},{scalar(3),scalar(4)},scalar(5),
                                             hex(str(6),scalar(7,1)));
            else if (op == "arc") c.ui.arc({scalar(1),scalar(2)},scalar(3),scalar(4),scalar(5),scalar(6),
                                           hex(str(7),scalar(8,1)));
            else {
                auto align = str(6, "left");
                check(align == "left" || align == "center" || align == "right", "invalid text alignment");
                c.ui.text(str(1), {scalar(2), scalar(3)}, scalar(4), hex(str(5), scalar(7, 1)),
                          align == "left" ? Align::Left : align == "center" ? Align::Center : Align::Right,scalar(8,0));
            }
            return 0;
        }

        if (op=="soundInfo") return result(sounds.inspect());
        if (drawing) throw std::runtime_error("ctx." + std::string(op) + " is unavailable in draw");
        if (op == "ragdoll3D") {
            const auto id = str(1);
            if (lua_type(L, 2) == LUA_TSTRING) {
                const auto path = resource(2, "assets/", {".json"});
                try {
                    const auto profile = c.readJson(path);
                    check(profile.contains("bones"), "ragdoll profile needs bones");
                    return result(animations.ragdoll(c, id, profile, optionalData(3)));
                } catch (const std::exception& error) {
                    throw std::invalid_argument(path + ": " + error.what());
                }
            }
            return nullable(animations.ragdoll(c, id, optionalData(2), optionalData(3)));
        }
        if (op == "navBake3D")
            return result(navigation.bake(str(1), c.world, optionalData(2), optionalData(3, Json::array()),
                                          optionalData(4, nullptr)));
        if (op == "navLoad3D") {
            if (lua_type(L, 2) == LUA_TSTRING)
                return result(navigation.loadAsset(str(1), data, resource(2, "assets/", {".json"})));
            return result(navigation.load(str(1), json(2)));
        }
        if (op == "navSave3D")
            return result(navigation.map(str(1)).save());
        if (op == "navInspect3D")
            return result(navigation.map(str(1)).inspect(lua_isnoneornil(L, 2) ? 0 : integer(2),
                                                         lua_isnoneornil(L, 3) ? 1024 : integer(3)));
        if (op == "navNearest3D")
            return nullable(navigation.nearest(str(1), json(2), scalar(3, .7f), scalar(4, .65f)));
        if (op == "navPath3D")
            return result(navigation.path(str(1), json(2), json(3)));
        if (op == "navBlock3D")
            return result(navigation.block(str(1), str(2), optionalData(3, nullptr)));
        if (op == "navLink3D") {
            auto& map = navigation.map(str(1));
            check(lua_isboolean(L, 3), "expected a link state");
            map.enable(str(2), flag(3));
            return result(map.revision());
        }
        if (op == "navSteer3D" && lua_istable(L, 2)) {
            check(lua_gettop(L) == 2, "expected navSteer3D(map, requests)");
            return script3d::steerGroup(*this, navigation);
        }
        if (op == "navSteer3D")
            return script3d::steer(*this, navigation);
        if (op == "navReset3D")
            return boolean(navigation.reset(str(1), str(2)));
        if (op=="sequence3D") {
            const auto name=str(1);
            check(!name.empty() && name.size()<=256,"expected a sequence name of 1..256 bytes");
            const auto keys=json(2);
            const auto found=sequences.find(name);
            const auto count=sequenceKeys-(found==sequences.end()?0:found->second.size())+keys.size();
            check(count<=8192,"Lua sequences exceed 8192 keys");
            auto stored=sequences.insert_or_assign(name,Sequence3D(c.world,keys));
            sequenceKeys=count;
            lua_pushnumber(L,stored.first->second.end());
            return 1;
        }
        if (op=="sample3D") {
            const auto found=sequences.find(str(1));
            check(found!=sequences.end(),"unknown 3D sequence");
            found->second.sample(c.world,scalar(2));
            return 0;
        }
        if (op=="path3D") {
            lua_pushnumber(L,paths.define(str(1),json(2)));
            return 1;
        }
        if (op == "animation3D")
            return result(animations.step(c, str(1), resource(2, "assets/", {".json"}), optionalData(3)));
        if (op == "syncLayers3D") {
            check(!drawing, "pose writes are unavailable in draw");
            animations.syncLayers(c, str(1), integer(2), resource(3, "assets/", {".json"}), json(4));
            return 0;
        }
        if (op == "inertia3D") {
            check(!drawing, "pose writes are unavailable in draw");
            if (lua_isboolean(L, 2) && !lua_toboolean(L, 2)) {
                auto& mesh = c.world.get(str(1)).mesh;
                if (mesh)
                    mesh->inertia.reset();
            } else {
                script3d::inertia(c, str(1), json(2));
            }
            return 0;
        }
        if (op == "spring3D") {
            if (lua_isboolean(L, 2) && !lua_toboolean(L, 2)) {
                auto& mesh = c.world.get(str(1)).mesh;
                if (mesh)
                    Spring3D::reset(*mesh);
                return 0;
            }
            return result(animations.spring(c, str(1), resource(2, "assets/", {".json"}), optionalData(3)));
        }
        if (op == "motionWarp3D")
            return result(animations.warp(c, str(1), resource(2, "assets/", {".json"}), json(3)));
        if (op=="animate") {
            script3d::animate(c.world.get(str(1)),str(2),optionalData(3));
            return 0;
        }
        if (op=="trail") {
            c.trail(str(1),xyz(json(2),false),hex(str(3)),scalar(4),scalar(5,.35f),scalar(6,1));
            return 0;
        }
        if (op=="ribbon") {
            c.ribbon(str(1),xyz(json(2),false),xyz(json(3),false),hex(str(4)),hex(str(5)),
                     scalar(6,.15f),scalar(7,1));
            return 0;
        }
        if (op=="emit") {
            const auto p=script3d::particle(json(1));
            if (!p.model.empty() && p.model!="@cube" && p.model!="@sphere") {
                validPath(p.model,"assets/");
                const auto ext=assetExtension(p.model);
                check(ext==".gltf" || ext==".glb","expected a glTF particle model");
            }
            if (!p.texture.empty()) {
                validPath(p.texture,"assets/");
                const auto ext=assetExtension(p.texture);
                check(ext==".png" || ext==".jpg" || ext==".jpeg","expected a particle image");
            }
            c.emit(p);
            return 0;
        }
        if (op=="freeze") { c.frozen=flag(1,true); return 0; }
        if (op=="actions") return result(script2d::actions(input,json(1),flag(2)));
        if (op=="region") {
            c.region(str(1),rect(2),lua_isnoneornil(L,6)?0:integer(6));
            return 0;
        }
        if (op=="move2D") return result(script2d::move(json(1),num(2),num(3),json(4)));
        if (op=="platformer") return result(script2d::platformer(json(1),json(2),json(3),optionalData(4)));
        if (op=="clip") return result(script2d::clip(optionalData(1,nullptr),str(2),json(3),
                                                   lua_isnoneornil(L,4)?1:integer(4),flag(5)));
        if (op=="follow2D") return result(script2d::follow(c,optionalData(1,nullptr),
                                          {scalar(2),scalar(3)},json(4),optionalData(5)));
        if (op == "random") {
            float lo = scalar(1, 0), hi = scalar(2, 1);
            check(lo <= hi, "expected random(low, high) with low <= high");
            lua_pushnumber(L, c.random(lo, hi));
            return 1;
        }
        if (op == "attach3D") {
            check(lua_gettop(L) == 3 || lua_gettop(L) == 4, "expected attach3D(id, parent, node [, localTransform])");
            std::optional<Transform> local;
            if (!lua_isnoneornil(L, 4)) {
                const auto options = json(4);
                check(options.is_object(), "expected a local attachment transform");
                auto& pose = local.emplace();
                for (const auto& [key, value] : options.items()) {
                    if (key == "position")
                        pose.position = xyz(value, false);
                    else if (key == "rotation")
                        pose.rotation = xyz(value, false);
                    else if (key == "scale")
                        pose.scale = xyz(value, false);
                    else
                        throw std::invalid_argument("attach3D: unknown transform field " + key);
                }
            }
            c.world.attach3D(str(1), str(2), str(3), local);
        } else if (op == "detach3D") {
            check(lua_gettop(L) == 1, "expected detach3D(id)");
            c.world.detach3D(str(1));
        } else if (op == "set")
            set(c.world.get(str(1)), json(2));
        else if (op == "create") {
            if (lua_isnoneornil(L, 3))
                return snapshot(&c.world.create(str(1), str(2, "")));
            return snapshot(&c.world.create(str(1), str(2), json(3)));
        } else if (op == "destroy")
            c.world.destroy(str(1));
        else if (op == "reset") c.reset();
        else if (op == "scene") c.scene(resource(1, "scenes/", {".json"}),optionalData(2));
        else if (op == "cells3D")
            return result(c.cells3D());
        else if (op == "stream3D") {
            std::vector<Vec3> sources;
            std::vector<std::string> pins;
            if (!lua_isnoneornil(L, 1)) {
                auto list = json(1);
                check(list.is_array() || (list.is_object() && list.empty()), "stream3D expects an array of points");
                for (const auto& p : list)
                    sources.push_back(xyz(p, false));
            }
            if (!lua_isnoneornil(L, 2)) {
                auto list = json(2);
                check(list.is_array() || (list.is_object() && list.empty()),
                      "stream3D expects an array of pinned cell ids");
                for (const auto& id : list)
                    pins.push_back(id.get<std::string>());
            }
            c.stream3D(std::move(sources), pins);
        } else if (op == "post")
            c.post(str(1), lua_isnoneornil(L, 2) ? Json(nullptr) : json(2));
        else if (op == "save") c.save(str(1), json(2));
        else if (op == "load") {
            auto value = c.load(str(1), Json(Json::value_t::discarded));
            if (value.is_discarded()) {
                if (lua_isnoneornil(L, 2)) { lua_pushnil(L); return 1; }
                return result(json(2));
            }
            return result(value);
        }
        else if (op == "readJson") return result(c.readJson(resource(1, "assets/", {".json"})));
        else if (op == "soundBank") sounds.load(c,resource(1,"assets/",{".json"}));
        else if (op == "cue") return boolean(sounds.play(c,str(1),script_audio::options(optionalData(2))));
        else if (op == "soundScene") sounds.scene(c,str(1),scalar(2,0),scalar(3,-1));
        else if (op == "soundLayer") sounds.layer(c,str(1),scalar(2),scalar(3,.08f));
        else if (op == "stopSoundScene") sounds.stop(c,scalar(1,.18f));
        else if (op == "prepareSoundScene") sounds.prepare(c,str(1));
        else if (op == "prepareAudio") c.audio.prepare(audioFile(1));
        else if (op == "headphones")
            return boolean(lua_isnoneornil(L, 1)
                               ? c.audio.headphones()
                               : c.audio.headphones(flag(1), lua_isnoneornil(L, 2) ? 4u : unsigned(integer(2))));
        else if (op == "bus") c.audio.bus(audioBus(str(1)),scalar(2),scalar(3,.06f));
        else if (op == "reverb") c.audio.reverb(room(1),scalar(2,.18f));
        else if (op == "play") c.audio.play(audioFile(1),scalar(2,1),scalar(3,0),scalar(4,1),audioMix(5));
        else if (op == "playOnce") return result(c.playOnce(str(1),audioFile(2),
                                                           scalar(3,1),scalar(4,0),scalar(5,1),audioMix(6)));
        else if (op == "spatial") c.audio.spatialFromCamera(audioFile(1),
            {scalar(2),scalar(3),scalar(4)},c.world.camera3d,scalar(5,1),scalar(6,18),scalar(7,1),audioMix(8));
        else if (op == "spatialLoop") c.audio.loopFromCamera(unsigned(integer(1)),audioFile(2),
            {scalar(3),scalar(4),scalar(5)},c.world.camera3d,scalar(6,1),scalar(7,18),scalar(8,1),scalar(9,.04f),
            audioMix(10));
        else if (op == "loop") c.audio.loop(unsigned(integer(1)),audioFile(2),
            scalar(3,1),scalar(4,0),scalar(5,1),scalar(6,.04f),audioMix(7));
        else if (op == "stopLoop") c.audio.stopLoop(unsigned(integer(1)),scalar(2,.12f));
        else if (op == "volume") c.audio.volume(scalar(1));
        else if (op == "music") c.audio.music(audioFile(1),scalar(2,.5f),flag(3,true),scalar(4,0),
                                              audioMix(5,AudioBus::Music));
        else if (op == "stopMusic") c.audio.stopMusic(scalar(1,0));
        else if (op == "log") c.log(str(1));
        else if (op == "warn") c.warn(str(1));
        else throw std::runtime_error("unknown Lua API command");
        return 0;
    }

    static int replaceState(lua_State* state) {
        auto& vm = owner(state);
        if (!vm.active || vm.drawing || lua_type(state, 2) != LUA_TSTRING ||
            stringAt(state, 2) != "state") return readOnly(state);
        pushBacking(state, 1);
        lua_pushvalue(state, 3);
        lua_setfield(state, -2, "state");
        return 0;
    }

    void context() {
        if (methods == LUA_NOREF) {
            lua_newtable(L);
            lua_newtable(L);
            // clang-format off
            for (auto name :
                 {"held",          "pressed",       "released",     "gamepad",      "clicked",    "mouseHeld",
                  "inputTrack",    "playInput",
                  "stream3D",      "cells3D",
                  "contacts3D",    "force3D",       "impulse3D",   "torque3D",    "angularImpulse3D", "joint3D",
                  "mousePressed",  "mouseReleased", "drag",         "touching",     "entity",     "project",
                  "mousePresses",  "pointerRay3D",  "hitSphere3D", "mouseDelta",
                  "worldToScreen", "screenToWorld", "array",        "image",        "rect",       "text",
                  "random",        "set",           "create",       "line",         "arc",        "gradient",
                  "menu",          "destroy",       "reset",        "scene",        "arrival",    "post", "save",
                  "load",          "readJson",      "play",         "playOnce",     "actions",    "move2D",
                  "platformer",    "clip",          "follow2D",     "sprite",       "camera3D",   "environment",
                  "ocean",         "light3D",       "probe3D",      "decal3D", "particles3D", "material3D",   "cameraRay",  "raycast",
                  "sweep3D",       "sweepAll3D",    "overlap3D",    "character3D",  "cameraBoom", "path3D",
                  "trace3D",       "traceAll3D",    "contact3D",
                  "along3D",       "nearest3D",     "look3D",       "animate",      "layer3D",    "socket",     "navBake3D",
                  "attach3D",      "detach3D",
                  "constraint3D",  "worldPoint",    "localPoint",   "footing3D",    "footContact3D","morph3D",    "animation3D",
                  "syncLayers3D",  "inertia3D", "spring3D",
                  "nodes3D", "nodeVisible3D", "cloth3D", "reaction3D","contactFit3D", "contactPair3D", "contactApproach3D", "ragdoll3D",
                  "animationGraph3D",
                  "motionMatch3D",
                  "motionWarp3D",
                  "navLoad3D",     "navSave3D",     "navInspect3D", "navNearest3D", "navPath3D",  "navBlock3D",
                  "navLink3D",     "navSteer3D",    "navReset3D",   "sequence3D",   "sample3D",   "waterAt",
                  "windAt",        "brush3D",       "plantPoint3D", "ripple3D",     "buoyancy3D",
                  "trail",         "ribbon",        "emit",         "freeze",       "region",     "glow", "light2D",
                  "music",         "stopMusic",     "spatial",      "loop",         "stopLoop",   "volume",
                  "spatialLoop",   "prepareAudio",  "headphones",   "bus",          "reverb",       "soundOcclusion",
                  "emitter3D",     "acousticZone",  "acousticInfo",
                  "soundBank",     "cue",           "soundScene",   "soundLayer",   "stopSoundScene",
                  "prepareSoundScene", "soundInfo",
                  "log",           "warn"}) {
                // clang-format on
                lua_pushstring(L, name);
                lua_pushcclosure(L, guarded<&Impl::api>, 1);
                lua_setfield(L, -2, name);
            }
            lua_setfield(L, -2, "__index");
            methods = luaL_ref(L, LUA_REGISTRYINDEX);
        }
        auto& c = *active;
        lua_createtable(L, 0, 10);
        lua_rawgeti(L, LUA_REGISTRYINDEX, methods);
        lua_setmetatable(L, -2);
        lua_pushinteger(L, lua_Integer(c.frame)); lua_setfield(L, -2, "frame");
        lua_pushinteger(L, c.seed); lua_setfield(L, -2, "seed");
        lua_pushinteger(L, c.width); lua_setfield(L, -2, "width");
        lua_pushinteger(L, c.height); lua_setfield(L, -2, "height");
        lua_pushnumber(L, c.time); lua_setfield(L, -2, "time");
        lua_pushnumber(L, c.worldTime); lua_setfield(L, -2, "worldTime");
        lua_pushboolean(L, c.frozen); lua_setfield(L, -2, "frozen");
        lua_pushnumber(L, c.input.wheel); lua_setfield(L, -2, "wheel");
        lua_pushlightuserdata(L, &nullMarker); lua_setfield(L, -2, "null");
        pushJson(vector(c.input.mouse));
        lua_newtable(L);
        lua_pushcfunction(L, [](lua_State* state) {
            if (lua_type(state, 2) != LUA_TSTRING) return 0;
            auto name = stringAt(state, 2);
            if (name != "x" && name != "y") return 0;
            lua_rawgeti(state, 1, name == "x" ? 1 : 2);
            return 1;
        });
        lua_setfield(L, -2, "__index");
        lua_setmetatable(L, -2);
        freeze(L);
        lua_setfield(L, -2, "mouse");
        pushJson(c.config, true); lua_setfield(L, -2, "config");
        pushJson(c.state, drawing); lua_setfield(L, -2, "state");
        freeze(L, replaceState);
    }

    int invoke() {
        context();
        lua_rawgeti(L, LUA_REGISTRYINDEX, current);
        lua_pushvalue(L, 1);
        lua_pushnumber(L, dt);
        lua_call(L, 2, 0);
        if (!drawing) {
            lua_getfield(L, 1, "state");
            auto next = json(-1);
            check(next.is_object(), "ctx.state must be a JSON object");
            active->state = std::move(next);
        }
        return 0;
    }
};

Script::Script(Assets& data, const std::string& entry)
    : impl_(std::make_unique<Impl>(data, entry)) {
    // The member already owns L if bootstrap fails. lua_close runs on unwind.
    impl_->run(Impl::guarded<&Impl::bootstrap>, entry + ":1 (load)");
}

Script::~Script() = default;

void Script::call(const char* hook, Context& ctx) {
    auto& vm = *impl_;
    auto it = vm.hooks.find(hook);
    if (it == vm.hooks.end()) return;
    vm.current = it->second.ref;
    vm.drawing = View(hook) == "draw";
    vm.active = &ctx;
    vm.run(Impl::guarded<&Impl::invoke>, it->second.location + " (" + hook + ")");
}

Json Script::inspect() const {
    return {{"language", LUA_RELEASE}, {"entry", impl_->entry}, {"files", impl_->files}};
}

uint64_t Script::liveCount() { return vmCount; }
uint64_t Script::liveBytes() { return vmBytes; }
} // namespace ifscape
