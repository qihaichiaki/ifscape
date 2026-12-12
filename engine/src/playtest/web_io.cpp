#include "playtest/io.hpp"
#include <emscripten.h>

// Only linked into development players. The regular HTML shell has no editor,
// file listener or download controls. The instance belongs to this Wasm Module.
EM_JS(int,ifs_io_start,(int noteLimit,int maxBytes),{
    if (Module['ifscapePlaytest']) return -1;
    const canvas=document.getElementById("canvas");
    if (!canvas) return -1;
    const events=new AbortController();
    const options={signal:events.signal};
    const fields=[];
    const picker=document.createElement("input");
    const pressed=new Set();
    const downloads=new Set();
    const io={
        fields, picker, canvas, downloads, error:0, bytes:null, reader:null, transfer:null,
        close() {
            events.abort();
            if (io.reader) io.reader.abort();
            for (const field of fields) field.remove();
            picker.remove();
            for (const url of downloads) URL.revokeObjectURL(url);
            downloads.clear();
            io.transfer=io.bytes=io.reader=null;
        },
        trim() {
            const note=fields[0];
            if (note.value.length<=noteLimit) return;
            const value=Array.from(note.value.slice(0,noteLimit*2)).slice(0,noteLimit).join("");
            if (value.length===note.value.length) return;
            const a=note.selectionStart, b=note.selectionEnd;
            note.value=value;
            note.setSelectionRange(Math.min(a,value.length),Math.min(b,value.length));
        },
        importFiles(files) {
            if (!files || !files.length) return;
            if (files.length!==1 || io.bytes || io.reader) { io.error=-2; return; }
            const file=files[0];
            if (!file.name.toLowerCase().endsWith(".iffeedback.json")) { io.error=-3; return; }
            if (!(file.size>0 && file.size<=maxBytes)) { io.error=-4; return; }
            try {
                const reader=io.reader=new FileReader();
                reader.addEventListener("error",()=>{ io.reader=null; io.error=-5; },options);
                reader.addEventListener("load",()=>{
                    io.reader=null;
                    const bytes=new Uint8Array(reader.result);
                    if (bytes.length!==file.size) { io.error=-5; return; }
                    try {
                        const decode=new TextDecoder("utf-8",{fatal:true});
                        for (let offset=0;offset<bytes.length;offset+=65536)
                            decode.decode(bytes.subarray(offset,offset+65536),{stream:true});
                        decode.decode();
                        io.bytes=bytes;
                    } catch (_) { io.error=-6; }
                },options);
                reader.readAsArrayBuffer(file);
            } catch (_) { io.reader=null; io.error=-5; }
        }
    };
    try {
        for (let i=0;i<2;++i) {
            const field=document.createElement("textarea");
            fields.push(field);
            field.id=i===0 ? "ifscape-note" : "ifscape-details";
            field.setAttribute("aria-label",i===0 ? "反馈意见" : "反馈详情");
            field.readOnly=i===1;
            field.spellcheck=false;
            field.autocomplete="off";
            if (i===0) field.maxLength=noteLimit*2+4;
            Object.assign(field.style,{
                position:"fixed",display:"none",boxSizing:"border-box",zIndex:"1",
                resize:"none",margin:"0",border:"0",outline:"0",padding:"0 .2em",
                background:"#142c3e",color:i===0?"#fff":"#c9e2ec",colorScheme:"dark",
                fontFamily:"Microsoft YaHei UI, Microsoft YaHei, system-ui, sans-serif",
                lineHeight:"1.45",whiteSpace:"pre-wrap",overflowWrap:"anywhere",
                overflow:"auto",scrollbarWidth:"thin",overscrollBehavior:"contain"
            });
            let composing=false;
            field.addEventListener("compositionstart",()=>{ composing=true; },options);
            field.addEventListener("compositionend",()=>{
                composing=false;
                if (i===0) io.trim();
            },options);
            if (i===0) field.addEventListener("input",e=>{
                if (!composing && !e.isComposing) io.trim();
            },options);
            field.addEventListener("focus",()=>{
                Module['ccall']("ifscape_input",null,["number","string","number","number","number"],[2,"",0,0,0]);
            },options);
            field.addEventListener("keydown",e=>{
                e.stopPropagation();
                pressed.add(e.code);
                if (composing || e.isComposing || e.keyCode===229) return;
                if (e.code==="Escape") {
                    e.preventDefault();
                    canvas.focus({preventScroll:true});
                }
                if (["F3","F5","F6","F7","F8","F9"].includes(e.code)) e.preventDefault();
            },options);
            field.addEventListener("keypress",e=>e.stopPropagation(),options);
            field.addEventListener("keyup",e=>e.stopPropagation(),options);
            document.body.appendChild(field);
        }
        // A key pressed while typing may be released after focus has moved.
        document.addEventListener("keyup",e=>{
            if (pressed.delete(e.code)) e.stopPropagation();
        },{capture:true,signal:events.signal});
        window.addEventListener("blur",()=>pressed.clear(),options);
        picker.id="ifscape-import";
        picker.type="file";
        picker.hidden=true;
        picker.accept=".iffeedback.json,.json";
        picker.addEventListener("change",()=>{
            io.importFiles(picker.files);
            picker.value="";
        },options);
        document.body.appendChild(picker);
        for (const type of ["dragover","drop"]) document.addEventListener(type,e=>{
            const transfer=e.dataTransfer;
            if (!transfer || !Array.from(transfer.types).includes("Files")) return;
            e.preventDefault();
            e.stopPropagation();
            if (type==="drop") io.importFiles(transfer.files);
            else transfer.dropEffect="copy";
        },{capture:true,signal:events.signal});
        Module['ifscapePlaytest']=io;
        return 0;
    } catch (_) {
        io.close();
        return -1;
    }
});

EM_JS(void,ifs_io_stop,(),{
    const io=Module['ifscapePlaytest'];
    if (io) io.close();
    delete Module['ifscapePlaytest'];
});

EM_JS(void,ifs_io_show,(int index,float x,float y,float w,float h,float font,int focus),{
    const io=Module['ifscapePlaytest'];
    const box=io.canvas.getBoundingClientRect();
    const field=io.fields[index];
    const bounds=[box.left+x*box.width,box.top+y*box.height,w*box.width,h*box.height,font*box.height];
    const css=bounds.map(n=>Math.round(n*100)/100+"px");
    const key=css.join(" ");
    if (field.dataset.bounds!==key) {
        field.dataset.bounds=key;
        Object.assign(field.style,{left:css[0],top:css[1],width:css[2],height:css[3],fontSize:css[4]});
    }
    if (field.style.display!=="block") field.style.display="block";
    if (focus && document.activeElement!==field) field.focus({preventScroll:true});
});

EM_JS(void,ifs_io_hide,(int index),{
    const io=Module['ifscapePlaytest'];
    const field=io.fields[index];
    if (field===document.activeElement) io.canvas.focus({preventScroll:true});
    if (field.style.display!=="none") field.style.display="none";
});

EM_JS(int,ifs_io_set,(int index,const char* data,int size),{
    try {
        const io=Module['ifscapePlaytest'];
        const field=io.fields[index];
        const decode=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true});
        const value=decode.decode(HEAPU8.subarray(data,data+size));
        if (value!==field.value) field.value=value;
        if (index===0) io.trim();
        return 0;
    } catch (_) { return -7; }
});

// Return a byte count first. Copy after std::string allocation so memory growth
// cannot invalidate a saved view of the Wasm heap, even for a 48 MiB import.
EM_JS(int,ifs_io_read,(int index),{
    const io=Module['ifscapePlaytest'];
    if (index<0) {
        if (io.error) {
            const code=io.error;
            io.error=0;
            return code;
        }
        if (!io.bytes) return 0;
        io.transfer=io.bytes;
        io.bytes=null;
    } else io.transfer=new TextEncoder().encode(io.fields[index].value);
    return io.transfer.length;
});

EM_JS(void,ifs_io_take,(char* destination),{
    const io=Module['ifscapePlaytest'];
    HEAPU8.set(io.transfer,destination);
    io.transfer=null;
});

EM_JS(int,ifs_io_open,(),{
    const io=Module['ifscapePlaytest'];
    if (io.bytes || io.reader) return -2;
    try {
        if (typeof io.picker.showPicker==="function") io.picker.showPicker();
        else io.picker.click();
        return 0;
    } catch (_) { return -8; }
});

EM_JS(int,ifs_io_save,(const char* name,const char* data,int size),{
    const io=Module['ifscapePlaytest'];
    const link=document.createElement("a");
    let url;
    try {
        const blob=new Blob([HEAPU8.subarray(data,data+size)],{type:"application/json;charset=utf-8"});
        url=URL.createObjectURL(blob);
        io.downloads.add(url);
        link.download=UTF8ToString(name);
        link.href=url;
        link.hidden=true;
        document.body.appendChild(link);
        link.click();
        return 0;
    } catch (_) { return -9; }
    finally {
        link.remove();
        if (url) setTimeout(()=>{
            if (io.downloads.delete(url)) URL.revokeObjectURL(url);
        },1000);
    }
});

EM_JS(int,ifs_io_random,(unsigned char* out,int count),{
    try {
        crypto.getRandomValues(HEAPU8.subarray(out,out+count));
        return 0;
    } catch (_) { return -10; }
});

namespace ifscape {
namespace {
using namespace playtest_io;

int checked(int code) {
    if (code>=0) return code;
    switch (code) {
        case -2: throw std::runtime_error("一次请选择一个反馈文件");
        case -3: throw std::runtime_error("请选择 .iffeedback.json 文件");
        case -4: throw std::runtime_error("反馈文件为空或超过 48 MiB");
        case -5: throw std::runtime_error("读取反馈文件失败");
        case -6: throw std::runtime_error("反馈文件不是 UTF-8");
        case -7: throw std::runtime_error("写入输入框失败");
        case -8: throw std::runtime_error("请单击导入按钮或拖入反馈文件");
        case -9: throw std::runtime_error("无法下载反馈文件");
        case -10: throw std::runtime_error("无法生成反馈编号");
        default: throw std::runtime_error("无法初始化反馈窗口");
    }
}

std::string read(int index) {
    int length=checked(ifs_io_read(index));
    std::string result(length,'\0');
    if (length) ifs_io_take(result.data());
    return result;
}

class WebIO final : public PlaytestIO {
public:
    WebIO() { checked(ifs_io_start(noteLimit,maxBytes)); }
    ~WebIO() override { ifs_io_stop(); }
    void show(int field,Rect box,float fontFraction,bool focus) override {
        checkField(field);
        ifs_io_show(field,box.x,box.y,box.w,box.h,fontFraction,focus);
    }
    void hide(int field) override {
        checkField(field);
        ifs_io_hide(field);
    }
    void set(int field,const std::string& text) override {
        checkField(field);
        if (text.size()>maxBytes || text.find('\0')!=std::string::npos)
            throw std::runtime_error("输入文字无效");
        checked(ifs_io_set(field,text.data(),int(text.size())));
    }
    std::string text(int field) override {
        checkField(field);
        return read(field);
    }
    void open() override { checked(ifs_io_open()); }
    std::string poll() override { return read(-1); }
    void save(const std::string& filename,const std::string& json) override {
        checkSave(filename,json);
        checked(ifs_io_save(filename.c_str(),json.data(),int(json.size())));
    }
    std::string nonce() override {
        RandomId bytes{};
        checked(ifs_io_random(bytes.data(),int(bytes.size())));
        return hexId(bytes);
    }
};
} // namespace

std::unique_ptr<PlaytestIO> createPlaytestIO(void*,const fs::path&) {
    return std::make_unique<WebIO>();
}
} // namespace ifscape
