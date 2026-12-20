using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Microsoft.Win32;
using Json = System.Collections.Generic.Dictionary<string, object>;

internal partial class Launcher {
    // Rows contain presentation only. Every edit or launch goes back through
    // the same Python command (including path checks) as Ifscape.Cli.exe.
    public class Row {
        public Json Data { get; set; }
        public string Title { get; set; }
        public string Subtitle { get; set; }
        public string Detail { get { return CompactPath(Subtitle); } }
        public string Badge { get; set; }
        public string Initial { get; set; }
        public Brush Tint { get; set; }
        public string Folder { get { return Get(Data, "path"); } }
        public Row(Json data, string title, string subtitle, string badge, string icon) {
            Data = data; Title = title; Subtitle = subtitle; Badge = badge;
            Initial = String.IsNullOrEmpty(icon) ? System.Globalization.StringInfo.GetNextTextElement(title + "·") : icon;
            var palette = new[] { "#2A6361", "#3B5079", "#705041", "#534D75", "#386079" };
            var color = palette[(uint)subtitle.GetHashCode() % palette.Length];
            Tint = new SolidColorBrush((Color)ColorConverter.ConvertFromString(color));
        }
    }

    private readonly Window window;
    private string library = "", page = "", details = "";
    private Row forkSource;
    private string forkToken;
    private bool busy, samples, examples, closed, nativeOnly, webOnly;
    private int refreshing, loadingCover;
    private readonly Dictionary<string, string> studios = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, string> selectedSites = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
    private string autoMinimized;
    private readonly List<Row> projects = new List<Row>();
    private readonly DispatcherTimer timer = new DispatcherTimer();
    private readonly Action<string> openAddress, copyText;
    private T Find<T>(string id) where T : FrameworkElement { return (T)window.FindName(id); }
    private Button Btn(string id) { return Find<Button>(id); }
    private TextBox Field(string id) { return Find<TextBox>(id); }
    private TextBlock Label(string id) { return Find<TextBlock>(id); }
    private ListBox List(string id) { return Find<ListBox>(id); }
    private void Show(string id, bool on) { Find<FrameworkElement>(id).Visibility = on ? Visibility.Visible : Visibility.Collapsed; }
    private static string Get(Json data, string key, string fallback = "") {
        object value;
        return data != null && data.TryGetValue(key, out value) && value != null ? Convert.ToString(value) : fallback;
    }
    private static Json Child(Json data, string key) {
        return data != null && data.ContainsKey(key) ? data[key] as Json : null;
    }
    private static bool Yes(Json data, string key) { return Get(data, key) == Boolean.TrueString; }
    private static IEnumerable<Json> Rows(Json data, string key) {
        var rows = data != null && data.ContainsKey(key) ? data[key] as System.Collections.IEnumerable : null;
        return rows == null ? Enumerable.Empty<Json>() : rows.OfType<Json>();
    }
    private static string Short(string id) { return id.Substring(0, Math.Min(7, id.Length)); }
    private static string CompactPath(string value) {
        if (value.Length < 50 || value[1] != ':' || value[2] != '\\') return value;
        // Distinguish long, similarly named copies while keeping the full
        // path available in the tooltip and for selection / search.
        string[] parts = value.Split('\\');
        if (parts.Length < 4) return value;
        string suffix = parts[parts.Length - 2] + "\\" + parts[parts.Length - 1];
        if (suffix.Length > 43) suffix = suffix.Substring(0, 16) + "…" + suffix.Substring(suffix.Length - 24);
        return parts[0] + "\\…\\" + suffix;
    }
    private void Note(string text, bool error = false, string extra = "") {
        var status = Label("Status");
        details = String.IsNullOrWhiteSpace(extra) ? text : extra;
        status.Text = text.Replace("\r", " ").Replace("\n", " ");
        status.ToolTip = details;
        status.Foreground = (Brush)window.Resources[error ? "Gold" : "Dim"];
        Show("More", error || extra.Length != 0);
    }
    private void Error(Exception e) {
        string reason = e.GetBaseException().Message;
        Note(reason.Split('\n')[0], true, reason);
        if (page == "Create" && busy) {
            Label("CreateIssue").Text = reason.Split('\n')[0];
            Show("CreateIssue", true);
            Label("CreateIssue").BringIntoView();
        }
    }

    [STAThread]
    public static void Main(string[] args) {
        try {
            var app = new Application();
            var ui = new Launcher(args, address => Process.Start(new ProcessStartInfo(address) { UseShellExecute = true }),
                                  text => Clipboard.SetText(text));
            app.Run(ui.window);
        } catch (Exception ex) {
            MessageBox.Show(ex.GetBaseException().Message, "若境中心 · 无法启动", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }

    [DllImport("user32.dll")]
    private static extern IntPtr LoadImageW(IntPtr module, IntPtr name, uint type, int width, int height, uint flags);
    [DllImport("user32.dll")]
    private static extern bool DestroyIcon(IntPtr icon);

    private static BitmapSource AppMark(double pixels) {
        // csc /win32icon embeds the icon group as IDI_APPLICATION. Let WPF
        // downsample the next available frame to the monitor's pixel size.
        const int IDI_APPLICATION = 32512, IMAGE_ICON = 1;
        int size = pixels <= 48 ? 48 : pixels <= 64 ? 64 : pixels <= 128 ? 128 : 256;
        var icon = LoadImageW(Marshal.GetHINSTANCE(typeof(Launcher).Module), (IntPtr)IDI_APPLICATION,
                              IMAGE_ICON, size, size, 0);
        if (icon == IntPtr.Zero) return null;
        try {
            return System.Windows.Interop.Imaging.CreateBitmapSourceFromHIcon(
                icon, Int32Rect.Empty, BitmapSizeOptions.FromEmptyOptions());
        } finally { DestroyIcon(icon); }
    }

    private Launcher(string[] args, Action<string> browser, Action<string> copy) {
        openAddress = browser;
        copyText = copy;
        using (var resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("Launcher.xaml"))
            window = (Window)XamlReader.Load(resource);
        var mark = Find<Image>("AppMark");
        mark.Source = AppMark(mark.Width * VisualTreeHelper.GetDpi(mark).DpiScaleX);
        window.DpiChanged += (sender, e) => mark.Source = AppMark(mark.Width * e.NewDpi.DpiScaleX);
        // Fit the primary work area on common laptop scaling settings.
        var area = SystemParameters.WorkArea;
        window.MinHeight = Math.Min(window.MinHeight, area.Height);
        window.Height = Math.Min(window.Height, area.Height);
        window.MinWidth = Math.Min(window.MinWidth, area.Width);
        window.Width = Math.Min(window.Width, area.Width);
        Label("Version").Text = "v" + typeof(Launcher).Assembly.GetName().Version.ToString(3);
        Navigation();
        WireViews();
        WirePlayer();
        window.ContentRendered += async delegate {
            await Refresh(null);
            if (args.Length == 1 && !closed)
                await Work(() => Open(args[0]), "正在读取已有工程…");
        };
        window.Closing += delegate(object sender, System.ComponentModel.CancelEventArgs e) {
            if (busy) {
                e.Cancel = MessageBox.Show(window, "操作正在进行。退出中心将不再自动打开新页面，已打开的工作台与常驻试玩仍会运行。确认退出？",
                    "若境中心", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes;
            }
            if (!e.Cancel) { closed = true; timer.Stop(); }
        };
        Btn("More").Click += delegate { MessageBox.Show(window, details, "若境中心 · 详细信息", MessageBoxButton.OK, MessageBoxImage.Information); };
        Btn("Refresh").Click += async delegate { await Refresh(SelectedPath()); };
        Btn("Browse").Click += delegate {
            try {
                var dialog = new OpenFileDialog { Title = "选择可信工程的 game.json", FileName = "game.json",
                                                 Filter = "若境工程 (game.json)|game.json", InitialDirectory = library };
                if (dialog.ShowDialog(window) == true) Browse(dialog.FileName);
            } catch (Exception ex) { Error(ex); }
        };
        Btn("Mine").Click += delegate { samples = false; ShowGames(null); };
        Btn("Samples").Click += delegate { samples = true; ShowGames(null); };
        Btn("NewProject").Click += delegate { CreatePage(); };
        Btn("Fork").Click += delegate {
            var row = List("Projects").SelectedItem as Row;
            if (row != null && !busy) CreatePage(row);
        };
        Btn("GuideNew").Click += delegate { if (!busy) CreatePage(); };
        Btn("GuideBack").Click += delegate { Go("Library"); };
        Btn("GuideRuns").Click += delegate { Go("Run"); };
        Btn("Back").Click += delegate { Go("Library"); };
        Btn("ChooseParent").Click += delegate { Choose("Parent"); };
        Btn("Basic").Click += delegate { Cards(false); };
        Btn("Examples").Click += delegate { Cards(true); };
        Find<RadioButton>("Optics").Checked += delegate { TemplateTarget(); };
        Find<RadioButton>("Optics").Unchecked += delegate { TemplateTarget(); };
        Find<ScrollViewer>("CreateScroll").SizeChanged += delegate(object sender, SizeChangedEventArgs e) {
            // Leave the title and parent in reach on high-DPI laptops.
            var cards = Find<System.Windows.Controls.Primitives.UniformGrid>("ExampleCards");
            double inset = Math.Max(4, Math.Min(13, Math.Floor((e.NewSize.Height - 270) / 6)));
            foreach (var card in cards.Children.OfType<RadioButton>()) card.Padding = new Thickness(12, inset, 12, inset);
        };
        Field("GameName").TextChanged += delegate { ResetCreation(); };
        Field("Parent").TextChanged += delegate { ResetCreation(); };
        Find<CheckBox>("IncludeArt").Click += delegate { ResetCreation(); };
        Field("Search").TextChanged += delegate { ShowGames(SelectedPath()); };
        Btn("Save").Click += async delegate {
            await Work(Save, forkSource != null && forkToken == null ? "正在核对原工程文件…" : "正在创建工程…");
        };
        Btn("Forget").Click += async delegate {
            string path = SelectedPath();
            if (path != null) await Work(async () => { await Query("hub", "forget", path); await Refresh(null); }, "正在更新最近列表…");
        };
        Btn("Enter").Click += delegate { StartSelected(); };
        Btn("WebStudio").Click += delegate { StartSelected(true); };
        Btn("NativePlay").Click += async delegate {
            string path = SelectedPath();
            if (path != null) await Work(async () => {
                var result = await Query("run", path, "-p", "windows", "--dev", "--detach", "-j", "3");
                Note("已启动 Windows 试玩。F8 留下反馈，退出后不保留本局存档。", false,
                    "进程 " + Get(result, "pid") + "\n" + Get(result, "executable"));
            }, "正在准备 Windows 原生试玩…");
        };
        Btn("CopyPath").Click += delegate { CopyProjectPath(); };
        Btn("ProjectUsage").Click += delegate { Go("Space"); };
        List("Projects").SelectionChanged += delegate { Details(); };
        List("Projects").MouseDoubleClick += delegate(object sender, MouseButtonEventArgs e) {
            if (ItemsControl.ContainerFromElement(List("Projects"), e.OriginalSource as DependencyObject) is ListBoxItem)
                StartSelected();
        };
        window.PreviewKeyDown += delegate(object sender, KeyEventArgs e) {
            if (Keyboard.Modifiers == ModifierKeys.Control) {
                if (e.Key == Key.N && page != "Create" && !busy) CreatePage();
                else if (e.Key == Key.O && !busy) Btn("Browse").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                else if (e.Key == Key.F && page == "Library") { Field("Search").Focus(); Field("Search").SelectAll(); }
                else if (e.Key == Key.C && page == "Library" && List("Projects").IsKeyboardFocusWithin) CopyProjectPath();
                else return;
            } else if (e.Key == Key.Escape && page == "Library") Field("Search").Clear();
            else if (e.Key == Key.Escape && !busy) Go("Library");
            else if (e.Key == Key.F5 && page != "Create" && page != "Guide" && page != "Export" && page != "Player") {
                var action = Btn(page == "Library" ? "Refresh" : page == "Run" ? "Poll" : page == "Space" ? "Measure" : "Diagnose");
                if (action.IsEnabled) action.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            } else if (e.Key == Key.Enter && !busy && !(Keyboard.FocusedElement is Button)) {
                if (page == "Library" && (List("Projects").IsKeyboardFocusWithin || Field("Search").IsKeyboardFocused)) StartSelected();
                else if (page == "Create" && Btn("Save").IsEnabled) Btn("Save").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                else return;
            } else return;
            e.Handled = true;
        };
    }

    private void Navigation() {
        foreach (string name in new[] { "Library", "Run", "Space", "Setup", "Guide" }) {
            string target = name;
            Btn(target + "Nav").Click += delegate { Go(target); };
        }
        Go("Library");
    }
    private void Active(string name, bool on) {
        Btn(name).Background = on ? new SolidColorBrush(Color.FromRgb(33, 63, 62)) : Brushes.Transparent;
        Btn(name).Foreground = (Brush)window.Resources[on ? "Mint" : "Dim"];
    }
    private void Go(string name) {
        timer.Stop();
        if (page == "Library" && name == "Space" && !samples) {
            focusStorage = SelectedPath();
            filterSpace = "All";
        }
        page = name;
        bool projectAction = name == "Create" || name == "Export" || name == "Player";
        foreach (string key in new[] { "Library", "Create", "Export", "Player", "Run", "Space", "Setup", "Guide" }) {
            Show(key, key == page);
            if (key != "Create" && key != "Export" && key != "Player")
                Active(key + "Nav", key == page || (projectAction && key == "Library"));
        }
        Show("Actions", !projectAction);
        if (page == "Library") Note("双击进入工作台。打开工程将运行其代码，请选择可信来源。");
        if (page == "Run") SelectRuns(nativeOnly ? RunView.Windows : RunView.Web);
        if (page == "Space") Measure();
        if (page == "Setup") Diagnose();
        if (page == "Guide") Note("中心负责管理工程和试玩，工作台负责当前工程的编辑与预览。");
    }

    private void Choose(string field) {
        try {
            using (var dialog = new System.Windows.Forms.FolderBrowserDialog()) {
                dialog.Description = field == "OutputParent" ? "选择导出父目录" : "选择工程的父目录";
                dialog.SelectedPath = field == "OutputParent" ? Field(field).Text : library;
                if (dialog.ShowDialog() == System.Windows.Forms.DialogResult.OK)
                    Field(field).Text = dialog.SelectedPath;
            }
        } catch (Exception ex) { Error(ex); }
    }
    private void CreatePage(Row source = null) {
        if (forkSource != null || source != null) Field("GameName").Clear();
        forkSource = source;
        Go("Create");
        Find<CheckBox>("CreateForWeb").IsChecked = webOnly;
        Find<ScrollViewer>("CreateScroll").ScrollToTop();
        Label("CreateHeading").Text = source == null ? "新建工程" : "从此工程新建";
        Label("CreateHint").Text = source == null ? "自动分配存档 ID。已有文件原样保留。" : "新工程使用独立存档，不会自动运行代码。";
        Show("TemplateBar", source == null);
        Show("ForkSource", source != null);
        if (source == null) Cards(false);
        else {
            Show("BasicCards", false); Show("ExampleCards", false); Show("ExampleHint", false);
            Label("ForkName").Text = source.Title;
            Label("ForkPath").Text = CompactPath(source.Folder);
            Label("ForkPath").ToolTip = source.Folder;
            Find<CheckBox>("IncludeArt").IsChecked = true;
            if (source.Title.Length <= 110 && source.Title.IndexOfAny(Path.GetInvalidFileNameChars()) < 0)
                Field("GameName").Text = source.Title + " 试验";
            Note("只复制已保存的内容。请先保存草稿，并确认有权复用该工程和素材。");
        }
        if (String.IsNullOrWhiteSpace(Field("Parent").Text)) Field("Parent").Text = library;
        Field("GameName").Focus();
        Field("GameName").SelectAll();
        ResetCreation();
    }
    private void ResetCreation() {
        forkToken = null;
        Show("ForkReview", false);
        Show("CreateIssue", false);
        Btn("Save").Content = forkSource == null ? "创建并打开工作台   →" : "核对复制内容   →";
        ShowPath();
    }
    private void Cards(bool useExamples) {
        examples = useExamples;
        Show("BasicCards", !examples); Show("ExampleCards", examples);
        Show("ExampleHint", examples);
        Active("Basic", !examples); Active("Examples", examples);
        TemplateTarget();
        Note(examples ? "将示例复制到新的独立目录，打开后即可修改。" : "从静态场景开始，稍后可在工作台调整画面和玩法。");
    }
    private void TemplateTarget() {
        bool optics = examples && Find<RadioButton>("Optics").IsChecked == true;
        var web = Find<CheckBox>("CreateForWeb");
        web.IsEnabled = !optics;
        if (!webOnly && (nativeOnly || optics)) web.IsChecked = false;
        Label("ExampleHint").Text = optics ?
            "星仪陈列室使用 Windows Direct3D 12，需要支持 DXR 1.1 的独立显卡。其他设备可从基础 3D 场景开始。" :
            "C++ 需要本机编译工具，可在「开发环境」中检查。";
    }
    private void ShowPath() {
        var title = Field("GameName").Text;
        var parent = Field("Parent").Text;
        Btn("Save").IsEnabled = !busy && !String.IsNullOrWhiteSpace(title) && !String.IsNullOrWhiteSpace(parent);
        string path = parent.TrimEnd('\\', '/') + "\\" + (title.Length == 0 ? "〈作品名称〉" : title);
        Label("Destination").Text = String.IsNullOrWhiteSpace(parent) ? "请选择父目录" : "创建位置    " + CompactPath(path);
        Label("Destination").ToolTip = path;
    }
    private async Task Save() {
        string title = Field("GameName").Text;
        string parent = Field("Parent").Text;
        CheckAbsolute(parent);
        if (forkSource != null) {
            await SaveFork(title, parent);
            return;
        }
        string template = Find<System.Windows.Controls.Primitives.UniformGrid>(examples ? "ExampleCards" : "BasicCards")
            .Children.OfType<RadioButton>().First(item => item.IsChecked == true).Tag.ToString();
        Json result = await Query("hub", "create", "--parent", parent, "--template", template, "--", title);
        string path = Get(result, "path");
        Field("GameName").Clear(); Field("Parent").Clear();
        Go("Library");
        SelectGame(result);
        try { await StartStudio(path, webOnly || Find<CheckBox>("CreateForWeb").IsChecked == true); }
        catch (Exception ex) {
            string reason = ex.Message;
            if (reason.Split('\n')[0].Length > 74) reason = "请查看详情，解决问题后重新打开工作台。\n" + reason;
            throw new Exception("工程已建好。" + reason + "\n工程位置    " + path);
        }
    }
    private async Task SaveFork(string title, string parent) {
        var args = new List<string> { "hub", "create", "--parent", parent, "--from", forkSource.Folder };
        bool preview = forkToken == null;
        if (Find<CheckBox>("IncludeArt").IsChecked != true) args.Add("--without-art");
        if (preview) args.Add("--preview");
        else args.AddRange(new[] { "--expect", forkToken });
        args.AddRange(new[] { "--", title });
        ResetCreation();
        var result = await Query(args.ToArray());
        if (preview) {
            if (Get(Child(result, "source"), "id") != Get(forkSource.Data, "id"))
                throw new Exception("原工程的存档 ID 已改变，请返回工程库刷新后重新选择。");
            string[] skipped = Rows(result, "omitted").Select(r => Get(r, "path")).ToArray();
            Label("ForkSummary").Text = "将复制    " + Summary(result);
            Label("ForkInputs").Text = "包括    " + String.Join("、", Rows(result, "included").Select(r => Get(r, "path")));
            string skip = String.Join("、", skipped);
            Label("ForkSkipped").Text = "不复制    存档、反馈、本机设置和其余隐藏项" +
                (skipped.Length == 0 ? "" : "\n未纳入    " + String.Join("、", skipped.Take(12)) +
                (skipped.Length > 12 ? " 等 " + skipped.Length + " 项，完整清单见详情" : ""));
            Label("ForkSkipped").ToolTip = skip.Length > 0 ? skip : null;
            Label("ForkIdentity").Text = "新存档 ID    " + Get(result, "id");
            Label("ForkIdentity").ToolTip = Get(result, "savePath");
            Show("ForkReview", true);
            forkToken = Get(result, "token");
            Btn("Save").Content = "创建独立工程   →";
            Note("请核对复制范围，特别留意外部依赖和授权文件。", false, skipped.Length > 0 ? "未复制的顶层项目\n" + skip : "");
            Find<FrameworkElement>("ForkReview").BringIntoView();
            return;
        }
        forkSource = null;
        Field("GameName").Clear(); Field("Parent").Clear();
        Go("Library");
        SelectGame(result);
        Note("独立工程已建好。确认来源可信后，可打开工作台。", false, Get(result, "path"));
    }
    private static void CheckAbsolute(string path) {
        if (path.Length < 3 || !Char.IsLetter(path[0]) || path[1] != ':' || (path[2] != '\\' && path[2] != '/'))
            throw new Exception("请选择本机完整目录，也可点击「浏览」选择父目录。");
    }
    private async void Browse(string file) { await Work(() => Open(file), "正在读取已有工程…"); }
    private async Task Open(string path, bool web = false) {
        var game = await Query("hub", "remember", path);
        Go("Library");
        SelectGame(game);
        await StartStudio(Get(game, "path"), web || webOnly);
    }
    private void SelectGame(Json game) {
        // An earlier asynchronous library read must not overwrite this selection.
        ++refreshing;
        Btn("Refresh").IsEnabled = true;
        string path = Get(game, "path");
        samples = Same(Path.GetDirectoryName(path), Path.Combine(App.Engine, "examples"));
        Field("Search").Clear();
        Row row = projects.Find(r => Same(r.Folder, path));
        if (row != null) projects.Remove(row);
        game["sample"] = samples;
        if (Get(game, "warning").Length == 0) game["recent"] = 1;
        if (row != null) foreach (string k in new[] { "web", "webs", "port", "inWorkspace", "issues" })
            if (row.Data.ContainsKey(k)) game[k] = row.Data[k];
        projects.Insert(0, GameRow(game));
        ShowGames(path);
    }

    private static bool Same(string a, string b) { return String.Equals(a, b, StringComparison.OrdinalIgnoreCase); }
    private string SelectedPath() {
        var row = List("Projects").SelectedItem as Row;
        return row == null ? null : row.Folder;
    }
    private void CopyProjectPath() {
        string folder = SelectedPath();
        if (String.IsNullOrEmpty(folder)) return;
        try {
            copyText(folder);
            Note("已复制工程完整路径，可在命令行中使用或交给协作者。");
        } catch (System.Runtime.InteropServices.ExternalException) {
            Note("剪贴板暂时不可用，请稍后重试。", true, folder);
        }
    }
    private static Row GameRow(Json game) {
        var path = Get(game, "path");
        var badge = game.ContainsKey("error") ? "失效" : Get(game, "warning").Length > 0 ? "未记入" :
                    Get(game, "recent").Length > 0 ? "最近" :
                    Rows(game, "webs").Any() ? "可试玩" : "";
        return new Row(game, Get(game, "title", Path.GetFileName(path)), path, badge, "");
    }

    private async Task Refresh(string select) {
        int run = ++refreshing;
        Btn("Refresh").IsEnabled = false;
        if (page == "Library") Note("正在读取工程库…");
        try {
            var data = await Query("hub", "library");
            if (run != refreshing || closed) return;
            library = Get(data, "library");
            var hosts = data.ContainsKey("luaPlayers") ? data["luaPlayers"] as System.Collections.IEnumerable : null;
            var platforms = hosts == null ? Enumerable.Empty<string>() : hosts.OfType<string>();
            nativeOnly = Get(data, "sdkMode") == "lua" && !platforms.Contains("web");
            webOnly = Get(data, "sdkMode") == "lua" && !platforms.Contains("windows");
            Show("WebStudio", !nativeOnly && !webOnly);
            Show("CreateForWeb", !nativeOnly && !webOnly);
            if (webOnly && Find<RadioButton>("Optics").IsChecked == true) Find<RadioButton>("Locomotion").IsChecked = true;
            Find<RadioButton>("Optics").IsEnabled = !webOnly;
            TemplateTarget();
            Btn("ExportGame").ToolTip = nativeOnly ? "为所选工程生成新的 Windows 游戏包" :
                webOnly ? "为所选工程生成新的 Web 游戏包" : "为所选工程生成新的 Windows 或 Web 游戏包";
            if (webOnly) Find<RadioButton>("ExportWeb").IsChecked = true;
            Label("ExportWindowsHint").Text = platforms.Contains("windows") ?
                "Lua 可直接导出 · C++ 需 MSVC" : "独立运行 · 需 MSVC 和 Windows SDK";
            Label("ExportWebHint").Text = nativeOnly ? "此工作包仅提供 Windows 播放器" :
                (platforms.Contains("web") ? "Lua 可直接导出 · 使用 HTTP 运行" : "现代桌面浏览器 · 通过 HTTP 运行");
            Find<RadioButton>("ExportWeb").IsEnabled = !nativeOnly;
            if (page == "Create" && Field("Parent").Text.Length == 0) Field("Parent").Text = library;
            Label("Version").Text = "v" + Get(data, "version") + "  " + Short(Get(data, "revision"));
            projects.Clear();
            projects.AddRange(Rows(data, "games").Select(GameRow));
            Show("WebRuns", !nativeOnly || projects.Any(row => Rows(row.Data, "webs").Any()));
            ShowGames(select ?? SelectedPath());
            if (page == "Library") {
                string warning = String.Join("\n", Rows(data, "issues").Select(i => Get(i, "path") + "  " + Get(i, "message")).Take(15));
                int count = Rows(data, "issues").Count();
                Note(count == 0 ? "工程库已更新。双击打开可信工程，或选择「存储空间」查看安装和历史产物。" :
                    "工程库已更新。另有 " + count + " 项待核对，点击「查看详情」了解原因。", false, warning);
            }
        } catch (Exception ex) {
            if (run == refreshing) {
                projects.Clear(); ShowGames(null);
                Error(ex);
            }
        } finally { if (run == refreshing) Btn("Refresh").IsEnabled = true; }
    }

    private void ShowGames(string select) {
        Active("Samples", samples); Active("Mine", !samples);
        Btn("Mine").Content = "我的工程  " + projects.Count(r => !Yes(r.Data, "sample"));
        var filter = Field("Search").Text.Trim();
        Show("SearchHint", filter.Length == 0);
        var rows = projects.Where(r => Yes(r.Data, "sample") == samples &&
            (r.Title + "\n" + r.Subtitle + "\n" + Get(r.Data, "id") + "\n" + Get(r.Data, "copy"))
                    .IndexOf(filter, StringComparison.OrdinalIgnoreCase) >= 0).ToList();
        SelectRows("Projects", rows, r => Same(r.Folder, select));
        Label("Empty").Text = filter.Length > 0 ? "找不到相符的工程。按 Esc 清除搜索。" : "还没有工程。点击「新建工程」或打开已有的 game.json。";
        Show("Empty", rows.Count == 0);
        Details();
    }
    private void SelectRows(string name, List<Row> rows, Predicate<Row> preferred) {
        var list = List(name);
        list.ItemsSource = rows;
        list.SelectedItem = rows.Find(preferred) ?? rows.FirstOrDefault();
        if (list.SelectedItem != null) list.ScrollIntoView(list.SelectedItem);
    }
    private void Details() {
        var current = List("Projects").SelectedItem as Row;
        var data = current == null ? null : current.Data;
        string path = Get(data, "path"), issue = Get(data, "error");
        bool ok = data != null && issue.Length == 0;
        Show("ProjectUsage", ok && Yes(data, "inWorkspace") && !samples);
        Show("EditPlayer", ok && !samples);
        Btn("EditPlayer").IsEnabled = ok && !samples && !busy;
        string[] warnings = Rows(data, "issues").Select(i => Get(i, "message")).Distinct().ToArray();
        string warning = Get(data, "warning");
        Show("GameIssue", warnings.Length > 0 || warning.Length > 0);
        Label("GameIssue").Text = warning.Length > 0 ? "未能更新最近记录。请复制工程路径，稍后从磁盘打开。" : warnings.FirstOrDefault() ?? "";
        Label("GameIssue").ToolTip = warning.Length > 0 ? warning :
            String.Join("\n", Rows(data, "issues").Select(i => Get(i, "path") + "   " + Get(i, "message")));
        Btn("Enter").IsEnabled = ok && !busy;
        Btn("Fork").IsEnabled = ok && !busy;
        Btn("NativePlay").IsEnabled = ok && !busy;
        Btn("ExportGame").IsEnabled = ok && !busy;
        Btn("Enter").Content = studios.ContainsKey(path) ? "工作台已打开" :
            webOnly ? "Web 工作台   →" : "Windows 工作台   →";
        Btn("Enter").IsEnabled &= !studios.ContainsKey(path);
        Btn("WebStudio").IsEnabled = Btn("Enter").IsEnabled;
        Show("Forget", issue.Length > 0 && Get(data, "recent").Length > 0);
        Label("Name").Text = current == null ? "选择工程" : current.Title;
        Label("Name").ToolTip = Label("Name").Text;
        Label("Info").Text = !ok ? (current == null ? "从模板开始，或打开已有工程。" : "位置已失效。请从磁盘重新打开。") :
            Get(data, "id") + "   ·   副本 " + Get(data, "copy");
        Label("Info").ToolTip = issue.Length > 0 ? issue : Label("Info").Text;
        Label("PathInfo").Text = samples ? "内置游戏随安装更新，请另存后再长期修改。" : CompactPath(path);
        Label("PathInfo").ToolTip = path;
        Show("CopyPath", path.Length > 0);
        var image = Find<Image>("Cover");
        string cover = Get(data, "cover").Length > 0 ? path : "";
        if (!Same(Convert.ToString(image.Tag), cover)) {
            image.Tag = cover;
            image.Source = null;
            LoadCover(cover, ++loadingCover);
        }
        var sites = Rows(data, "webs").ToList();
        Show("PreviewBox", ok && sites.Count > 0);
        var options = Find<ComboBox>("Sites");
        options.Items.Clear();
        foreach (var site in sites) {
            var directory = Get(site, "path");
            var parent = Path.GetFileName(Path.GetDirectoryName(directory));
            options.Items.Add(new ComboBoxItem { Content = parent + " / " + Path.GetFileName(directory), Tag = directory, ToolTip = directory });
        }
        string chosen;
        if (!selectedSites.TryGetValue(path, out chosen) || !sites.Any(item => Same(Get(item, "path"), chosen)))
            chosen = Get(data, "web");
        options.SelectedIndex = sites.FindIndex(item => Same(Get(item, "path"), chosen));
        bool choose = sites.Count > 1 || options.SelectedIndex == -1;
        Show("Sites", choose);
        Label("PreviewHint").Text = choose ? "请选择试玩版本" :
            "网页试玩   ·   " + (Get(data, "port", "0") == "0" ? "临时端口" : "端口 " + Get(data, "port"));
        Label("PreviewHint").ToolTip = Get(data, "web");
        Btn("Play").IsEnabled = options.SelectedItem != null && !busy;
    }
    private async void LoadCover(string folder, int generation) {
        if (String.IsNullOrEmpty(folder)) return;
        try {
            await Task.Delay(100);
            if (generation != loadingCover || closed) return;
            var reply = await Query("hub", "cover", folder);
            if (generation != loadingCover || closed) return;
            var bitmap = await Task.Run(() => {
                using (var stream = new MemoryStream(Convert.FromBase64String(Get(reply, "png")))) {
                    var image = new BitmapImage();
                    image.BeginInit(); image.StreamSource = stream; image.CacheOption = BitmapCacheOption.OnLoad;
                    if (Count(reply, "height") > Count(reply, "width")) image.DecodePixelHeight = 820;
                    else image.DecodePixelWidth = 820;
                    image.EndInit(); image.Freeze();
                    return image;
                }
            });
            if (generation == loadingCover && !closed) Find<Image>("Cover").Source = bitmap;
        } catch (Exception) { /* The built-in illustration stays visible if a cover is unreadable. */ }
    }
    private async void StartSelected(bool web = false) {
        if (!Btn("Enter").IsEnabled) return;
        string path = SelectedPath();
        if (path != null) await Work(() => Open(path, web), "正在确认工程路径…");
    }


    private void Visit(string value) {
        var uri = new Uri(value);
        if (uri.Scheme != "http" || uri.Host != "127.0.0.1" || uri.UserInfo.Length > 0)
            throw new Exception("本机地址无效，请刷新后重试。");
        openAddress(uri.AbsoluteUri);
    }
    private async Task StartStudio(string path, bool web) {
        if (closed || studios.ContainsKey(path)) return;
        string target = web ? "web" : "windows";
        string title = web ? "Web 工作台" : "Windows 工作台";
        Note("正在准备 " + title + "，完成后将在默认浏览器打开编辑器。");
        var command = App.Launch(new[] { "studio", "open", path, "--target", target, "--no-open", "-j", "3", "--json" }, true);
        var process = Process.Start(command);
        var diagnostic = process.StandardError.ReadToEndAsync();
        bool watching = false;
        var elapsed = Stopwatch.StartNew();
        var clock = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
        clock.Tick += delegate {
            if (!closed && page == "Library" && Same(SelectedPath(), path)) {
                string duration = ((int)elapsed.Elapsed.TotalSeconds).ToString() + " 秒";
                Btn("Enter").Content = "准备工作台    ·    " + duration;
                Note("正在准备 " + title + "，已用 " + duration + "。C++ 首次编译可能需要几分钟。");
            }
        };
        clock.Start();
        try {
            string line = await process.StandardOutput.ReadLineAsync();
            Json reply = Parse(line, line == null ? await diagnostic : "");
            if (closed) return;
            studios[path] = Get(reply, "url");
            WatchStudio(path, process, diagnostic);
            watching = true;
            try { Visit(studios[path]); }
            catch (Exception) {
                throw new Exception("未能启动浏览器。请检查默认浏览器设置，工作台在首次连接超时后会自动退出。");
            }
            Note("已打开 " + title + "。在「文件」中选择「关闭工作台」可返回工程库。");
            if (page == "Library" && Same(SelectedPath(), path) && window.WindowState != WindowState.Minimized) {
                autoMinimized = path;
                window.WindowState = WindowState.Minimized;
            }
        } finally {
            clock.Stop();
            if (!watching) process.Dispose();
        }
    }
    private async void WatchStudio(string path, Process process, Task<string> diagnostic) {
        bool released = false;
        try {
            var rest = process.StandardOutput.ReadToEndAsync();
            await Task.Run(() => process.WaitForExit());
            await rest;
            string error = await diagnostic;
            if (closed) return;
            studios.Remove(path);
            released = true;
            if (Same(autoMinimized, path)) {
                if (window.WindowState == WindowState.Minimized) window.WindowState = WindowState.Normal;
                autoMinimized = null;
            }
            if (page == "Library") await Refresh(SelectedPath());
            if (process.ExitCode != 0) Note("工作台异常退出。请检查工程和环境后重试。", true, error);
        } catch (Exception ex) { if (!closed) Error(ex); }
        finally {
            if (!released) studios.Remove(path);
            process.Dispose();
        }
    }
    private async Task Work(Func<Task> action, string message) {
        if (busy || closed) return;
        busy = true;
        try {
            foreach (string id in new[] { "Actions", "GuideNew", "Create", "Enter", "Fork", "EditPlayer", "Player", "WebStudio", "NativePlay", "ExportGame", "Export", "Play", "Release", "Stop", "UseLibrary" })
                Find<FrameworkElement>(id).IsEnabled = false;
            Find<ProgressBar>("Busy").IsIndeterminate = true;
            Note(message);
            await action();
        } catch (Exception ex) { if (!closed) Error(ex); }
        finally {
            busy = false;
            foreach (string id in new[] { "Actions", "GuideNew", "Create", "Export", "Player", "UseLibrary" }) Find<FrameworkElement>(id).IsEnabled = true;
            Find<ProgressBar>("Busy").IsIndeterminate = measuring;
            ShowPath(); Details(); SessionDetails();
        }
    }
    private static Json Parse(string line, string diagnostic) {
        if (String.IsNullOrEmpty(line)) throw new Exception(String.IsNullOrWhiteSpace(diagnostic)
            ? "没有收到本机响应。请确认 Runtime 和 Engine 目录完整。" : diagnostic.Trim());
        var result = new JavaScriptSerializer { MaxJsonLength = 33554432 }.Deserialize<Json>(line);
        if (!Yes(result, "ok")) {
            var error = Child(result, "error");
            var reason = Get(error, "message", "本机命令失败。");
            foreach (string key in new[] { "remedy", "reason", "source", "path", "file", "log" }) {
                string value = Get(error, key);
                if (value.Length > 0) reason += "\n" + (key == "log" && value.Length > 1600
                    ? "…\n" + value.Substring(value.Length - 1600) : value.Substring(0, Math.Min(1600, value.Length)));
            }
            throw new Exception(reason);
        }
        return result;
    }
    private static async Task<Json> Query(params string[] args) {
        // Put --json before positional arguments so a title beginning with
        // a dash can be passed verbatim after an argparse end-of-options mark.
        var config = App.Launch(new[] { "--json" }.Concat(args).ToArray(), true);
        using (var process = Process.Start(config)) {
            var diagnostic = process.StandardError.ReadToEndAsync();
            var output = process.StandardOutput.ReadToEndAsync();
            await Task.Run(() => process.WaitForExit());
            string text = await output, detail = await diagnostic;
            return await Task.Run(() => Parse(text, detail));
        }
    }
}
