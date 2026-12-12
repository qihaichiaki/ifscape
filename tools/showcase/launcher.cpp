// Standalone launcher for the two packaged samples. No dependency on the engine or Python.
#include <windows.h>
#include <windowsx.h>
#include <shellapi.h>
#include <objidl.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <filesystem>
#include <memory>
#include <string>
#include <vector>
using std::min;
using std::max;
#include <gdiplus.h>

namespace {
namespace fs=std::filesystem;
using namespace Gdiplus;
constexpr int width=1080,height=668;
constexpr float left=40, top=107, cardWidth=488, cardHeight=485, pitch=512;
constexpr auto title=L"若境引擎  ·  Ifscape Engine";
struct Sample {
    const wchar_t *id,*zh,*en,*kind,*about,*keys,*aboutEn,*keysEn;
    DWORD accent;
};
constexpr Sample games[]={
    {L"tide", L"汐光游记",L"Tidekeeper",L"2D    /    01",
     L"穿过水母群，找回九颗汐光珠，唤醒海月门。",
     L"WASD 游动    空格冲刺    Esc 暂停",
     L"Guide a golden ray to the nine pearls and the moon gates.",
     L"WASD   Swim     Space   Dash     Esc   Pause",0xff8ef2ce},
    {L"vale",L"风铃谷",L"Bells of the Vale",L"3D    /    02",
     L"在云海上滑翔，敲响三座风塔的铜铃。",
     L"WASD 移动    空格滑翔    E 交互",
     L"Glide over the clouds and ring the bells of three islands.",
     L"WASD   Move     Space   Glide     E   Interact",0xffffcc83}
};
fs::path root;
std::array<std::unique_ptr<Image>,2> covers;
std::array<PROCESS_INFORMATION,2> players{};
int focus=0, pressed=-1;
bool chinese=true;

void label(Graphics& g,const wchar_t* text,float x,float y,float size,DWORD color,
           bool bold=false,bool localized=false) {
    Font font(localized&&chinese?L"Microsoft YaHei UI":L"Segoe UI",size,
              bold?FontStyleBold:FontStyleRegular,UnitPixel);
    SolidBrush brush{Color(color)};
    g.DrawString(text,-1,&font,PointF(x,y),StringFormat::GenericTypographic(),&brush);
}
void rounded(GraphicsPath& path,float x,float y,float w,float h,float r) {
    path.AddArc(x,y,2*r,2*r,180,90);
    path.AddArc(x+w-2*r,y,2*r,2*r,270,90);
    path.AddArc(x+w-2*r,y+h-2*r,2*r,2*r,0,90);
    path.AddArc(x,y+h-2*r,2*r,2*r,90,90);
    path.CloseFigure();
}
void draw(Graphics& g,int w,int h) {
    g.ScaleTransform(float(w)/width,float(h)/height);
    g.SetSmoothingMode(SmoothingModeAntiAlias);
    g.SetInterpolationMode(InterpolationModeHighQualityBicubic);
    g.SetTextRenderingHint(TextRenderingHintAntiAliasGridFit);
    LinearGradientBrush backdrop(Point(0,0),Point(width,height),Color(0xff122932),Color(0xff09161f));
    g.FillRectangle(&backdrop,0,0,width,height);
    SolidBrush mint(Color(0xff93efca)),gold(Color(0xffffc878)),ink(Color(0xff10262b));
    const PointF ridge[]={{41,72},{62,28},{71,46},{60,67}};
    const PointF hill[]={{65,72},{76,50},{87,72}};
    g.FillPolygon(&mint,ridge,4); g.FillPolygon(&gold,hill,3);
    g.FillEllipse(&gold,77,33,8,8);
    label(g,L"Ifscape",103,27,32,0xfff4fbfa,true);
    label(g,L"ENGINE",106,66,11.5f,0xff99b8bf,true);
    label(g,chinese?L"若境引擎     /     示例游戏":L"Sample collection",251,42,16,0xffabc5cb,false,true);
    label(g,L"WINDOWS     /     v" IFSCAPE_VERSION,893,47,13,0xffb5cbd0,true);
    for (int i=0;i<2;++i) {
        const auto& game=games[i];
        const float x=left+i*pitch, y=top;
        GraphicsPath shape;
        rounded(shape,x,y,cardWidth,cardHeight,20);
        SolidBrush panel(Color(i==focus?0xff1b3640:0xff172f39));
        g.FillPath(&panel,&shape);
        const auto saved=g.Save();
        g.SetClip(&shape);
        g.DrawImage(covers[i].get(),RectF(x,y,cardWidth,cardWidth*9/16.f));
        g.Restore(saved);
        Pen line(Color(i==focus?game.accent:0xff37515b),i==focus?2.25f:1.f);
        g.DrawPath(&line,&shape);
        label(g,game.kind,x+24,y+294,13,game.accent,true);
        if (chinese) {
            label(g,game.zh,x+22,y+318,31,0xfffaf8ee,true,true);
            label(g,game.en,x+(i?130:162),y+334,15,0xffa0c0c7);
        } else label(g,game.en,x+23,y+315,32,0xfffaf8ee,true);
        label(g,chinese?game.about:game.aboutEn,x+24,y+368,16,0xffecf3ef,false,true);
        label(g,chinese?game.keys:game.keysEn,x+24,y+431,14,0xffb9cfd5,false,true);
        GraphicsPath action;
        rounded(action,x+334,y+412,130,48,24);
        SolidBrush button(Color(pressed==i?0xfff3f6ee:game.accent));
        g.FillPath(&button,&action);
        const PointF play[]={{x+354,y+429},{x+354,y+443},{x+365,y+436}};
        g.FillPolygon(&ink,play,3);
        label(g,chinese?L"开始游玩":L"Play",x+373,y+425,16,0xff10242c,true,true);
    }
    label(g,chinese?L"方向键选择      Enter 启动      Esc 关闭":L"Arrows to choose     Enter to play     Esc to quit",
          42,620,14,0xff9db8bf,false,true);
    label(g,chinese?L"游戏中按 Tab 可隐藏界面":L"Tab hides the in-game HUD",
          858,620,14,0xff9db8bf,false,true);
}
int hit(HWND window,LPARAM point) {
    RECT r;
    GetClientRect(window,&r);
    const float x=float(GET_X_LPARAM(point))*width/max(1L,r.right);
    const float y=float(GET_Y_LPARAM(point))*height/max(1L,r.bottom);
    if (y>=top && y<=top+cardHeight)
        for (int i=0;i<2;++i) if (x>=left+i*pitch && x<left+i*pitch+cardWidth) return i;
    return -1;
}
void openSample(HWND window,int index) {
    auto& child=players[index];
    if (child.hProcess) {
        if (WaitForSingleObject(child.hProcess,0)==WAIT_TIMEOUT) {
            EnumWindows([](HWND w,LPARAM pid)->BOOL{
                DWORD owner{};
                GetWindowThreadProcessId(w,&owner);
                if (owner!=pid || !IsWindowVisible(w)) return TRUE;
                ShowWindow(w,SW_RESTORE);
                SetForegroundWindow(w);
                return FALSE;
            },LPARAM(child.dwProcessId));
            return;
        }
        CloseHandle(child.hProcess);
        child={};
    }
    const auto name=std::wstring(games[index].id);
    const auto folder=root/name;
    const auto file=folder/(name+L".exe");
    STARTUPINFOW startup{};
    startup.cb=sizeof(startup);
    if (!CreateProcessW(file.c_str(),nullptr,nullptr,nullptr,FALSE,0,nullptr,folder.c_str(),&startup,&child)) {
        MessageBoxW(window,file.c_str(),L"Cannot start game",MB_ICONERROR);
        return;
    }
    CloseHandle(child.hThread);
    child.hThread=nullptr;
}

LRESULT CALLBACK handle(HWND w,UINT msg,WPARAM key,LPARAM data) {
    switch (msg) {
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: {
        PAINTSTRUCT ps{};
        HDC dc=BeginPaint(w,&ps);
        RECT r; GetClientRect(w,&r);
        if (r.right>0 && r.bottom>0) {
            Bitmap buffer(r.right,r.bottom,PixelFormat32bppPARGB);
            { Graphics g(&buffer); draw(g,r.right,r.bottom); }
            Graphics screen(dc);
            screen.DrawImage(&buffer,0,0,r.right,r.bottom);
        }
        EndPaint(w,&ps);
        return 0;
    }
    case WM_MOUSEMOVE: {
        int selected=hit(w,data);
        if (selected>=0 && selected!=focus) { focus=selected; InvalidateRect(w,nullptr,FALSE); }
        SetCursor(LoadCursorW(nullptr,selected>=0?IDC_HAND:IDC_ARROW));
        return 0;
    }
    case WM_LBUTTONDOWN:
        pressed=hit(w,data);
        if (pressed>=0) {focus=pressed; SetCapture(w); InvalidateRect(w,nullptr,FALSE);}
        return 0;
    case WM_LBUTTONUP: {
        int selected=hit(w,data), prior=pressed;
        pressed=-1;
        ReleaseCapture();
        InvalidateRect(w,nullptr,FALSE);
        if (selected>=0 && selected==prior) openSample(w,selected);
        return 0;
    }
    case WM_CAPTURECHANGED:
        pressed=-1; InvalidateRect(w,nullptr,FALSE); return 0;
    case WM_KEYDOWN:
        if ((data&(1L<<30))!=0) return 0;
        if (key==VK_ESCAPE) DestroyWindow(w);
        else if (key==VK_RETURN || key==VK_SPACE) openSample(w,focus);
        else if (key=='1'||key=='2') openSample(w,int(key-'1'));
        else if (key==VK_LEFT || key==VK_RIGHT || key==VK_TAB) {
            focus=1-focus; InvalidateRect(w,nullptr,FALSE);
        }
        return 0;
    case WM_DPICHANGED: {
        const RECT& r=*reinterpret_cast<RECT*>(data);
        SetWindowPos(w,nullptr,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOZORDER|SWP_NOACTIVATE);
        return 0;
    }
    case WM_DESTROY: PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(w,msg,key,data);
}

// Render the exact same launcher surface for automated layout checks.
int snapshot(const wchar_t* output) {
    UINT count{},bytes{};
    if (GetImageEncodersSize(&count,&bytes)!=Ok || bytes==0) return 2;
    std::vector<unsigned char> data(bytes);
    auto* encoders=reinterpret_cast<ImageCodecInfo*>(data.data());
    if (GetImageEncoders(count,bytes,encoders)!=Ok) return 2;
    Bitmap buffer(width,height,PixelFormat32bppPARGB);
    { Graphics g(&buffer); draw(g,width,height); }
    for (UINT i=0;i<count;++i) if (wcscmp(encoders[i].MimeType,L"image/png")==0)
        return buffer.Save(output,&encoders[i].Clsid)==Ok?0:2;
    return 2;
}
int run(HINSTANCE instance) {
    std::wstring file(32768,L'\0');
    file.resize(GetModuleFileNameW(nullptr,file.data(),DWORD(file.size())));
    root=fs::path(file).parent_path();
    chinese=FontFamily(L"Microsoft YaHei UI").IsAvailable();
    for (int i=0;i<2;++i) {
        const auto cover=root/L"covers"/(std::wstring(games[i].id)+L"_vista.png");
        covers[i]=std::make_unique<Image>(cover.c_str());
        if (covers[i]->GetLastStatus()!=Ok) {
            MessageBoxW(nullptr,cover.c_str(),L"Missing cover. Extract the complete archive.",MB_ICONERROR);
            return 2;
        }
    }
    int argc{};
    auto args=CommandLineToArgvW(GetCommandLineW(),&argc);
    if (args && argc==3 && wcscmp(args[1],L"--snapshot")==0) {
        const auto code=snapshot(args[2]);
        LocalFree(args);
        return code;
    }
    if (args) LocalFree(args);
    WNDCLASSW wc{};
    wc.hInstance=instance;
    wc.lpszClassName=L"IfscapeShowcase";
    wc.lpfnWndProc=handle;
    wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    wc.hIcon=LoadIconW(instance,L"GLFW_ICON");
    if (!RegisterClassW(&wc)) return 2;
    const DWORD style=WS_CAPTION|WS_SYSMENU|WS_MINIMIZEBOX;
    RECT area{};
    SystemParametersInfoW(SPI_GETWORKAREA,0,&area,0);
    const int aw=area.right-area.left, ah=area.bottom-area.top;
    const UINT dpi=GetDpiForSystem();
    const double scale=min({dpi/96.,.94*aw/width,.88*ah/height});
    RECT r={0,0,int(std::round(width*scale)),int(std::round(height*scale))};
    AdjustWindowRectExForDpi(&r,style,FALSE,0,dpi);
    const int w=r.right-r.left,h=r.bottom-r.top;
    auto window=CreateWindowW(wc.lpszClassName,title,style,area.left+(aw-w)/2,area.top+(ah-h)/2,
                              w,h,nullptr,nullptr,instance,nullptr);
    if (!window) return 2;
    ShowWindow(window,SW_SHOWNORMAL);
    MSG event{};
    while (GetMessageW(&event,nullptr,0,0)>0) {
        TranslateMessage(&event); DispatchMessageW(&event);
    }
    return 0;
}
} // namespace

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR,int) {
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    GdiplusStartupInput input;
    ULONG_PTR cookie{};
    if (GdiplusStartup(&cookie,&input,nullptr)!=Ok) return 2;
    int code=run(instance);
    for (auto& image:covers) image.reset();
    for (auto& player:players) if (player.hProcess) CloseHandle(player.hProcess);
    GdiplusShutdown(cookie);
    return code;
}
