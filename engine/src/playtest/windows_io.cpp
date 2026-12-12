#include "playtest/io.hpp"
#include <windows.h>
#include <bcrypt.h>
#include <commctrl.h>
#include <commdlg.h>
#include <shellapi.h>

#include <algorithm>
#include <cmath>
#include <utility>

#include "platform/windows_paths.hpp"

namespace ifscape {
namespace {
using namespace playtest_io;

std::wstring toWide(const std::string& text) {
    if (text.empty()) return {};
    if (text.size()>maxBytes || text.find('\0')!=std::string::npos)
        throw std::runtime_error("输入文字无效");
    int length=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,text.data(),int(text.size()),nullptr,0);
    std::wstring result(length,L'\0');
    if (!length || !MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,text.data(),int(text.size()),result.data(),length))
        throw std::runtime_error("输入文字不是 UTF-8");
    return result;
}

std::wstring getText(HWND edit) {
    int length=GetWindowTextLengthW(edit);
    if (!length) return {};
    std::wstring result(length+1,L'\0');
    int copied=GetWindowTextW(edit,result.data(),length+1);
    if (!copied) throw std::runtime_error("读取输入框失败");
    result.resize(copied);
    return result;
}

// EDIT stores CRLF and UTF-16. Count each newline and surrogate pair once,
// matching the LF and Unicode scalar values returned by the browser.
size_t noteEnd(std::wstring_view value) {
    size_t i=0;
    for (int n=0;n<noteLimit && i<value.size();++n) {
        wchar_t ch=value[i++];
        if (i<value.size() && ((ch==L'\r' && value[i]==L'\n') ||
            (IS_HIGH_SURROGATE(ch) && IS_LOW_SURROGATE(value[i])))) ++i;
    }
    return i;
}

struct File {
    HANDLE handle;
    ~File() { if (handle!=INVALID_HANDLE_VALUE) CloseHandle(handle); }
};

std::string readFeedback(const std::wstring& path) {
    constexpr std::wstring_view suffix=L".iffeedback.json";
    if (path.size()<=suffix.size() || _wcsicmp(path.c_str()+path.size()-suffix.size(),suffix.data()))
        throw std::runtime_error("请选择 .iffeedback.json 文件");
    File file{CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr)};
    LARGE_INTEGER length{};
    if (file.handle==INVALID_HANDLE_VALUE || GetFileType(file.handle)!=FILE_TYPE_DISK ||
        !GetFileSizeEx(file.handle,&length)) throw std::runtime_error("无法打开反馈文件");
    if (length.QuadPart<=0 || length.QuadPart>maxBytes)
        throw std::runtime_error("反馈文件为空或超过 48 MiB");
    std::string result(size_t(length.QuadPart),'\0');
    DWORD copied=0;
    if (!ReadFile(file.handle,result.data(),DWORD(result.size()),&copied,nullptr) || copied!=result.size())
        throw std::runtime_error("读取反馈文件失败");
    if (!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,result.data(),int(result.size()),nullptr,0))
        throw std::runtime_error("反馈文件不是 UTF-8");
    return result;
}

class WindowsIO final : public PlaytestIO {
    struct Field {
        HWND window{};
        HFONT font{};
        int pixels{};
        RECT bounds{};
        bool shown{};
    };
    static constexpr UINT_PTR baseId=0x4950;
    Field fields_[2];
    HWND parent_{};
    HBRUSH background_{};
    fs::path directory_;
    std::wstring pending_;
    bool composing_{}, trimming_{}, badEdit_{}, badDrop_{}, alreadyAccepting_{};

    Field& fieldAt(int field) {
        checkField(field);
        if (!parent_ || !fields_[field].window) throw std::runtime_error("输入框已关闭");
        return fields_[field];
    }

    void release() {
        if (parent_) {
            RemoveWindowSubclass(parent_,windowProc,baseId);
            if (!alreadyAccepting_) DragAcceptFiles(parent_,FALSE);
        }
        for (auto& f:fields_) {
            if (f.window) {
                RemoveWindowSubclass(f.window,windowProc,baseId);
                DestroyWindow(f.window);
            }
            if (f.font) DeleteObject(f.font);
        }
        if (background_) DeleteObject(background_);
    }

    void trimNote() {
        HWND note=fields_[0].window;
        if (composing_ || trimming_ || !note || GetWindowTextLengthW(note)<=noteLimit) return;
        auto value=getText(note);
        DWORD end=DWORD(noteEnd(value));
        if (end>=value.size()) return;
        DWORD a=0,b=0;
        trimming_=true;
        SendMessageW(note,EM_GETSEL,reinterpret_cast<WPARAM>(&a),reinterpret_cast<LPARAM>(&b));
        SendMessageW(note,EM_SETSEL,end,-1);
        SendMessageW(note,EM_REPLACESEL,FALSE,reinterpret_cast<LPARAM>(L""));
        SendMessageW(note,EM_SETSEL,std::min(a,end),std::min(b,end));
        trimming_=false;
    }

    // No I/O or exceptions through a Windows message callback. poll() reads
    // the selected file and reports errors in the panel on the next frame.
    void dropped(HDROP drop) noexcept {
        try {
            UINT length=DragQueryFileW(drop,0,nullptr,0);
            if (!pending_.empty() || DragQueryFileW(drop,0xffffffff,nullptr,0)!=1 ||
                !length || length>=32768) badDrop_=true;
            else {
                std::wstring path(length+1,L'\0');
                if (DragQueryFileW(drop,0,path.data(),length+1)!=length) badDrop_=true;
                else {
                    path.resize(length);
                    pending_=std::move(path);
                }
            }
        } catch (...) { badDrop_=true; }
        DragFinish(drop);
    }

    static LRESULT CALLBACK windowProc(HWND window,UINT message,WPARAM w,LPARAM l,
                                       UINT_PTR id,DWORD_PTR data) {
        auto& io=*reinterpret_cast<WindowsIO*>(data);
        HWND note=io.fields_[0].window, details=io.fields_[1].window;
        if (message==WM_NCDESTROY) {
            RemoveWindowSubclass(window,windowProc,id);
            if (window==io.parent_) io.parent_=nullptr;
            for (auto& f:io.fields_) if (window==f.window) f.window=nullptr;
        } else if (message==WM_DROPFILES) {
            io.dropped(reinterpret_cast<HDROP>(w));
            return 0;
        } else if (window==io.parent_) {
            HWND control=reinterpret_cast<HWND>(l);
            if ((message==WM_CTLCOLOREDIT || message==WM_CTLCOLORSTATIC) && control &&
                (control==note || control==details)) {
                HDC dc=reinterpret_cast<HDC>(w);
                SetBkColor(dc,RGB(20,44,62));
                SetTextColor(dc,control==note? RGB(255,255,255):RGB(201,226,236));
                return reinterpret_cast<LRESULT>(io.background_);
            }
            if (message==WM_COMMAND && control==note && HIWORD(w)==EN_CHANGE) {
                try { io.trimNote(); } catch (...) { io.badEdit_=true; }
            }
            if (message==WM_LBUTTONDOWN || message==WM_RBUTTONDOWN || message==WM_MBUTTONDOWN) {
                HWND focus=GetFocus();
                if (focus && (focus==note || focus==details)) SetFocus(window);
            }
        } else {
            if (message==WM_IME_STARTCOMPOSITION) io.composing_=true;
            if (message==WM_IME_ENDCOMPOSITION) {
                auto result=DefSubclassProc(window,message,w,l);
                io.composing_=false;
                try { io.trimNote(); } catch (...) { io.badEdit_=true; }
                return result;
            }
            if (message==WM_KEYDOWN && !io.composing_) {
                if (w==VK_ESCAPE) {
                    SetFocus(io.parent_);
                    return 0;
                }
                if (w=='A' && GetKeyState(VK_CONTROL)<0) {
                    SendMessageW(window,EM_SETSEL,0,-1);
                    return 0;
                }
            }
            if (message==WM_CHAR && !io.composing_ && (w==VK_ESCAPE || w==1)) return 0;
        }
        return DefSubclassProc(window,message,w,l);
    }

public:
    WindowsIO(HWND parent,const fs::path& directory):parent_(parent),directory_(directory) {
        if (!IsWindow(parent_)) throw std::runtime_error("反馈窗口无效");
        alreadyAccepting_=(GetWindowLongPtrW(parent_,GWL_EXSTYLE)&WS_EX_ACCEPTFILES)!=0;
        try {
            background_=CreateSolidBrush(RGB(20,44,62));
            if (!background_ || !SetWindowSubclass(parent_,windowProc,baseId,reinterpret_cast<DWORD_PTR>(this)))
                throw std::runtime_error("无法初始化反馈窗口");
            DragAcceptFiles(parent_,TRUE);
            for (int i=0;i<2;++i) {
                auto& edit=fields_[i].window;
                DWORD style=WS_CHILD|ES_MULTILINE|ES_AUTOVSCROLL|ES_WANTRETURN|ES_NOHIDESEL;
                if (i==1) style|=ES_READONLY|WS_VSCROLL;
                edit=CreateWindowExW(0,L"EDIT",L"",style,0,0,0,0,parent_,reinterpret_cast<HMENU>(baseId+i),
                                     GetModuleHandleW(nullptr),nullptr);
                if (!edit || !SetWindowSubclass(edit,windowProc,baseId,reinterpret_cast<DWORD_PTR>(this)))
                    throw std::runtime_error("无法创建反馈输入框");
                DragAcceptFiles(edit,TRUE);
                SendMessageW(edit,EM_SETLIMITTEXT,i==0 ? noteLimit*2+4 : 0x7ffffffe,0);
            }
        } catch (...) { release(); throw; }
    }
    ~WindowsIO() override { release(); }

    void show(int field,Rect box,float fontFraction,bool focus) override {
        auto& f=fieldAt(field);
        RECT client{};
        if (!GetClientRect(parent_,&client)) throw std::runtime_error("无法定位输入框");
        if (!client.right || !client.bottom) return;
        RECT bounds{std::lround(client.right*box.x),std::lround(client.bottom*box.y),
                    std::lround(client.right*(box.x+box.w)),std::lround(client.bottom*(box.y+box.h))};
        int pixels=std::max(1,int(std::lround(client.bottom*fontFraction)));
        if (pixels!=f.pixels) {
            HFONT font=CreateFontW(-pixels,0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,
                OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH,L"Microsoft YaHei UI");
            if (!font) throw std::runtime_error("无法创建反馈字体");
            SendMessageW(f.window,WM_SETFONT,reinterpret_cast<WPARAM>(font),TRUE);
            if (f.font) DeleteObject(f.font);
            f.font=font;
            f.pixels=pixels;
        }
        if (!f.shown || !EqualRect(&bounds,&f.bounds)) {
            if (!SetWindowPos(f.window,nullptr,bounds.left,bounds.top,
                bounds.right-bounds.left,bounds.bottom-bounds.top,SWP_NOZORDER|SWP_NOACTIVATE|SWP_SHOWWINDOW))
                throw std::runtime_error("无法定位输入框");
            f.bounds=bounds;
            f.shown=true;
        }
        if (focus && IsWindowVisible(parent_) && GetForegroundWindow()==parent_) SetFocus(f.window);
    }

    void hide(int field) override {
        auto& f=fieldAt(field);
        if (!f.shown) return;
        if (GetFocus()==f.window) SetFocus(parent_);
        ShowWindow(f.window,SW_HIDE);
        f.shown=false;
    }

    void set(int field,const std::string& text) override {
        auto& f=fieldAt(field);
        auto value=toWide(text);
        if (field==0) value.resize(noteEnd(value));
        std::wstring lines;
        lines.reserve(value.size());
        for (size_t i=0;i<value.size();++i) {
            if (value[i]==L'\r') {
                if (i+1<value.size() && value[i+1]==L'\n') ++i;
                lines+=L"\r\n";
            } else if (value[i]==L'\n') lines+=L"\r\n";
            else lines+=value[i];
        }
        if (lines==getText(f.window)) return;
        if (!SetWindowTextW(f.window,lines.c_str())) throw std::runtime_error("写入输入框失败");
    }

    std::string text(int field) override {
        auto value=getText(fieldAt(field).window);
        if (field==0) value.resize(noteEnd(value));
        value.erase(std::remove(value.begin(),value.end(),L'\r'),value.end());
        if (value.empty()) return {};
        int length=WideCharToMultiByte(CP_UTF8,0,value.data(),int(value.size()),nullptr,0,nullptr,nullptr);
        std::string result(length,'\0');
        if (!length || !WideCharToMultiByte(CP_UTF8,0,value.data(),int(value.size()),result.data(),length,nullptr,nullptr))
            throw std::runtime_error("无法转换输入文字");
        return result;
    }

    void open() override {
        if (!IsWindowVisible(parent_)) throw std::runtime_error("隐藏窗口无法显示文件选择器");
        if (!pending_.empty()) throw std::runtime_error("请稍后再选择反馈文件");
        std::wstring path(32768,L'\0');
        OPENFILENAMEW dialog{};
        dialog.lStructSize=sizeof(dialog);
        dialog.hwndOwner=parent_;
        dialog.lpstrFilter=L"若境反馈包 (*.iffeedback.json)\0*.iffeedback.json\0";
        dialog.lpstrFile=path.data();
        dialog.nMaxFile=DWORD(path.size());
        dialog.Flags=OFN_FILEMUSTEXIST|OFN_PATHMUSTEXIST|OFN_NOCHANGEDIR|OFN_EXPLORER|OFN_HIDEREADONLY|OFN_DONTADDTORECENT;
        if (GetOpenFileNameW(&dialog)) pending_=path.c_str();
        else if (CommDlgExtendedError()) throw std::runtime_error("无法打开文件选择器");
    }

    std::string poll() override {
        if (std::exchange(badEdit_,false)) throw std::runtime_error("无法更新反馈文字");
        if (std::exchange(badDrop_,false)) throw std::runtime_error("一次请拖入一个反馈文件");
        if (pending_.empty()) return {};
        return readFeedback(std::exchange(pending_,{}));
    }

    void save(const std::string& filename,const std::string& json) override {
        checkSave(filename,json);
        for (;;) {
            try {
                writeNew(filename,json);
                return;
            } catch (const std::exception&) {
                auto chosen=chooseSaveFolder(parent_,L"反馈未保存。请选择另存目录，或取消并保留草稿。");
                if (chosen.empty()) throw;
                directory_=chosen;
            }
        }
    }

    void writeNew(const std::string& filename,const std::string& json) {
        std::error_code ec;
        fs::create_directories(directory_,ec);
        if (ec) throw std::runtime_error("无法创建反馈目录");
        auto path=directory_/toWide(filename);
        File file{CreateFileW(path.c_str(),GENERIC_WRITE|DELETE,0,nullptr,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr)};
        if (file.handle==INVALID_HANDLE_VALUE) {
            DWORD error=GetLastError();
            if (error==ERROR_FILE_EXISTS || error==ERROR_ALREADY_EXISTS)
                throw std::runtime_error("反馈文件已存在，未覆盖");
            throw std::runtime_error("无法创建反馈文件");
        }
        DWORD written=0;
        if (GetFileType(file.handle)!=FILE_TYPE_DISK ||
            !WriteFile(file.handle,json.data(),DWORD(json.size()),&written,nullptr) ||
            written!=json.size() || !FlushFileBuffers(file.handle)) {
            // Remove only the newly created, still exclusively owned file.
            FILE_DISPOSITION_INFO remove{TRUE};
            SetFileInformationByHandle(file.handle,FileDispositionInfo,&remove,sizeof(remove));
            throw std::runtime_error("写入反馈文件失败");
        }
    }

    std::string nonce() override {
        RandomId bytes{};
        if (BCryptGenRandom(nullptr,bytes.data(),ULONG(bytes.size()),BCRYPT_USE_SYSTEM_PREFERRED_RNG)<0)
            throw std::runtime_error("无法生成反馈编号");
        return hexId(bytes);
    }
};
} // namespace

std::unique_ptr<PlaytestIO> createPlaytestIO(void* parent,const fs::path& directory) {
    return std::make_unique<WindowsIO>(static_cast<HWND>(parent),directory);
}
} // namespace ifscape
