using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;
using Json = System.Collections.Generic.Dictionary<string, object>;

internal class Launcher {
    public class Game {
        public string Title { get; set; }
        public string Folder { get; set; }
        public string Id { get; set; }
        public int Cases { get; set; }
        public bool Sample { get; set; }
    }

    private readonly Window window;
    private string library;
    private bool samples, busy;
    private readonly List<Game> games = new List<Game>();
    private T Find<T>(string id) where T : FrameworkElement { return (T)window.FindName(id); }
    private ListBox List { get { return Find<ListBox>("Projects"); } }
    private string Id { get { return Find<TextBox>("GameId").Text.Trim(); } }
    private void Note(string text) {
        var status = Find<TextBlock>("Status");
        status.Text = text;
        status.ToolTip = text;
    }

    [STAThread]
    public static void Main(string[] args) {
        try {
            var application = new Application();
            var ui = new Launcher(args);
            application.Run(ui.window);
        } catch (Exception ex) {
            MessageBox.Show(ex.GetBaseException().Message, "若境 · 无法启动", MessageBoxButton.OK, MessageBoxImage.Error);
        }
    }

    private Launcher(string[] args) {
        using (var resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("Launcher.xaml"))
            window = (Window)XamlReader.Load(resource);
        Find<TextBlock>("Version").Text = "v" + typeof(Launcher).Assembly.GetName().Version.ToString(3);
        window.ContentRendered += async delegate {
            await Work(async () => {
                await Refresh(null);
                if (args.Length == 1) await Open(Path.GetFullPath(args[0]));
            }, "正在读取工程…");
        };
        window.Closing += delegate(object s, System.ComponentModel.CancelEventArgs e) {
            if (busy) { window.WindowState = WindowState.Minimized; e.Cancel = true; }
        };
        Find<Button>("Refresh").Click += async delegate { await Work(() => Refresh(null), "正在读取工程…"); };
        Find<Button>("Browse").Click += async delegate {
            var dialog = new OpenFileDialog { Title = "选择可信工程的 game.json", FileName = "game.json",
                                             Filter = "若境工程 (game.json)|game.json", InitialDirectory = library };
            if (dialog.ShowDialog(window) == true)
                await Work(() => Open(dialog.FileName), "正在启动工作台…");
        };
        Find<Button>("Mine").Click += delegate { samples = false; ShowGames(null); };
        Find<Button>("Samples").Click += delegate { samples = true; ShowGames(null); };
        Find<Button>("NewProject").Click += delegate { Editing(true); };
        Find<Button>("Back").Click += delegate { Editing(false); };
        Find<TextBox>("GameId").TextChanged += delegate { ShowPath(); };
        Find<Button>("Save").Click += async delegate { await Work(Save, "正在创建工程…"); };
        Find<Button>("Enter").Click += delegate { StartSelected(); };
        List.SelectionChanged += delegate { Details(); };
        List.MouseDoubleClick += delegate(object sender, MouseButtonEventArgs e) {
            if (ItemsControl.ContainerFromElement(List, e.OriginalSource as DependencyObject) is ListBoxItem)
                StartSelected();
        };
        window.PreviewKeyDown += delegate(object s, KeyEventArgs e) {
            if (busy) return;
            if (Find<Grid>("Picker").IsVisible) {
                if (e.Key == Key.Enter && !(Keyboard.FocusedElement is Button)) StartSelected();
            } else if (e.Key == Key.Escape) Editing(false);
        };
    }

    private void ShowPath() {
        Find<TextBlock>("Destination").Text = library + Path.DirectorySeparatorChar + Id;
    }

    private void Editing(bool creating) {
        Find<Grid>("Picker").Visibility = creating ? Visibility.Collapsed : Visibility.Visible;
        Find<Border>("Create").Visibility = creating ? Visibility.Visible : Visibility.Collapsed;
        Find<StackPanel>("Actions").Visibility = creating ? Visibility.Hidden : Visibility.Visible;
        if (creating) {
            ShowPath();
            Find<TextBox>("GameName").Focus();
            Note("创建后可在「我的工程」中打开。");
        } else Note(library);
    }

    private async Task Save() {
        string title = Find<TextBox>("GameName").Text.Trim();
        if (title.Length == 0 || !System.Text.RegularExpressions.Regex.IsMatch(Id, "^[a-z][a-z0-9_]{0,47}$"))
            throw new Exception("请填写名称和有效的工程 ID，例如 lantern_01。");
        if (games.Any(g => g.Id == Id))
            throw new Exception("已有相同 ID 的工程，请换一个 ID。");
        string template = Find<RadioButton>("Three").IsChecked == true ? "3d" :
                          Find<RadioButton>("Two").IsChecked == true ? "2d" :
                          Find<RadioButton>("Platformer").IsChecked == true ? "platformer" : "lua";
        Json result = await Query("new", Id, "--template", template, "--title=" + title);
        samples = false;
        Editing(false);
        Find<TextBox>("GameName").Clear();
        Find<TextBox>("GameId").Clear();
        await Refresh((string)result["path"]);
    }

    private async Task Refresh(string select) {
        var data = await Query("paths", "get", "games");
        library = (string)((Json)((Json)data["paths"])["games"])["path"];
        var results = await Query("list");
        games.Clear();
        foreach (Json row in (System.Collections.IEnumerable)results["games"]) {
            if (row.ContainsKey("error")) continue;
            string path = (string)row["path"];
            games.Add(new Game { Title = Convert.ToString(row["title"]), Folder = path, Id = (string)row["id"],
                Cases = ((System.Collections.ICollection)row["tests"]).Count,
                Sample = path.StartsWith(Path.Combine(App.Engine, "games") + "\\", StringComparison.OrdinalIgnoreCase) });
        }
        ShowGames(select);
    }

    private void ShowGames(string select) {
        foreach (string tab in new[] { "Samples", "Mine" }) {
            bool on = (tab == "Samples") == samples;
            Find<Button>(tab).Background = on ? new SolidColorBrush(Color.FromRgb(49, 61, 74)) : Brushes.Transparent;
            Find<Button>(tab).Foreground = (Brush)window.Resources[on ? "Mint" : "Dim"];
        }
        var rows = games.Where(g => g.Sample == samples).ToList();
        List.ItemsSource = rows;
        List.SelectedItem = rows.Find(g => g.Folder == select) ?? rows.FirstOrDefault();
        if (List.SelectedItem != null) List.ScrollIntoView(List.SelectedItem);
        Find<TextBlock>("Empty").Visibility = rows.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        Note(samples ? "内置示例随版本更新。长期创作时，请将示例复制到自己的工程目录。" : "工程目录    " + library);
        Details();
    }

    private void Details() {
        var item = List.SelectedItem as Game;
        Find<Button>("Enter").IsEnabled = item != null;
        Find<TextBlock>("Name").Text = item == null ? "选择工程" : item.Title;
        Find<TextBlock>("Info").Text = item == null ? "打开已有工程，或从模板开始" :
            item.Id + "     ·     " + item.Cases + " 条回放";
        var cover = Find<Image>("Cover");
        cover.Source = null;
        if (item == null) return;
        string file = Path.Combine(item.Folder, "cover.png");
        if (!File.Exists(file)) return;
        try {
            using (var stream = File.OpenRead(file)) {
                var image = new BitmapImage();
                image.BeginInit();
                image.StreamSource = stream;
                image.CacheOption = BitmapCacheOption.OnLoad;
                image.DecodePixelWidth = 780;
                image.EndInit();
                cover.Source = image;
            }
        } catch (Exception) { /* Optional project cover. */ }
    }

    private async void StartSelected() {
        var project = List.SelectedItem as Game;
        if (project != null) await Work(() => Open(project.Folder), "正在准备工作台…");
    }

    private async Task Open(string path) {
        Note("正在构建并启动工作台，首次编译可能需要几分钟。完成后将在默认浏览器中打开。");
        await Query("studio", "open", path, "--no-open");
        window.WindowState = WindowState.Normal;
        await Refresh(path);
    }

    private async Task Work(Func<Task> action, string message) {
        if (busy) return;
        busy = true;
        try {
            foreach (string id in new[] { "Picker", "Create", "Actions" }) Find<FrameworkElement>(id).IsEnabled = false;
            Find<ProgressBar>("Busy").IsIndeterminate = true;
            Note(message);
            await action();
        } catch (Exception ex) {
            window.WindowState = WindowState.Normal;
            string reason = ex.GetBaseException().Message;
            Note("操作未完成，请检查工程和开发环境。");
            MessageBox.Show(window, reason, "若境 · 操作未完成", MessageBoxButton.OK, MessageBoxImage.Warning);
        } finally {
            foreach (string id in new[] { "Picker", "Create", "Actions" }) Find<FrameworkElement>(id).IsEnabled = true;
            Find<ProgressBar>("Busy").IsIndeterminate = false;
            busy = false;
        }
    }

    private async Task<Json> Query(params string[] args) {
        var config = App.Launch(args.Concat(new[] { "--json" }).ToArray(), true);
        using (var p = Process.Start(config)) {
            var diagnostic = p.StandardError.ReadToEndAsync();
            string line = await p.StandardOutput.ReadLineAsync();
            var rest = p.StandardOutput.ReadToEndAsync();
            Json result = null;
            if (line != null) result = new JavaScriptSerializer { MaxJsonLength = 16777216 }.Deserialize<Json>(line);
            if (result != null && (bool)result["ok"] && args[0] == "studio") {
                try {
                    var address = new Uri((string)result["url"]);
                    if (address.Scheme != "http" || address.Host != "127.0.0.1") throw new Exception("工作台地址无效。");
                    Process.Start(new ProcessStartInfo(address.AbsoluteUri) { UseShellExecute = true });
                } catch {
                    if (!p.HasExited) p.Kill(); // No client was launched and no draft can exist yet.
                    throw;
                }
                Note("工作台已在浏览器打开。请选择「文件 → 关闭工作台」返回工程列表。");
                window.WindowState = WindowState.Minimized;
            }
            await Task.Run(() => p.WaitForExit());
            await rest;
            string detail = (await diagnostic).Trim();
            if (result == null)
                throw new Exception(detail.Length > 0 ? detail : "启动失败。请确认 Runtime 和 Engine 目录完整。");
            if (!(bool)result["ok"]) throw new Exception(Convert.ToString(((Json)result["error"])["message"]));
            if (p.ExitCode != 0) throw new Exception(detail.Length > 0 ? detail : "工作台异常退出。");
            return result;
        }
    }
}
