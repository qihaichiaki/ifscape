using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;
using Json = System.Collections.Generic.Dictionary<string, object>;

internal partial class Launcher {
    // The executable presents the CLI's values and exact preview. The Python
    // transaction owns all file reads, image conversion and writeback.
    private Json playerSource;
    private bool fillingPlayer;
    private string playerIcon, playerCover;
    private string[] playerApply;

    private void WirePlayer() {
        Btn("EditPlayer").Click += async delegate {
            var row = List("Projects").SelectedItem as Row;
            if (row != null) await Work(() => ReadPlayer(row.Data), "正在读取作品设置…");
        };
        Btn("PlayerBack").Click += delegate { Go("Library"); };
        Btn("ReloadPlayer").Click += async delegate {
            await Work(() => ReadPlayer(playerSource), "正在重新读取作品设置…");
        };
        Btn("BuildPlayer").Click += async delegate {
            if (!Same(Get(playerSource, "path"), SelectedPath())) { Note("请返回工程库重新选择工程。", true); return; }
            await Work(PrepareExport, "正在核对工程来源与导出设置…");
        };
        Btn("UndoPlayer").Click += async delegate {
            await Work(() => PreviewPlayer(true), "正在核对上一次保存的原稿…");
        };
        Btn("SavePlayer").Click += async delegate {
            if (playerApply == null) await Work(() => PreviewPlayer(false), "正在核对改动…");
            else await Work(ApplyPlayer, "正在保存作品设置和原稿备份…");
        };
        Btn("ChooseIcon").Click += delegate { SelectPicture(true); };
        Btn("ChooseCover").Click += delegate { SelectPicture(false); };
        foreach (string id in new[] { "PlayerTitle", "PlayerWidth", "PlayerHeight" })
            Field(id).TextChanged += delegate { PlayerChanged(); };
        foreach (string id in new[] { "PlayerRenderer", "PlayerTextures" })
            Find<ComboBox>(id).SelectionChanged += delegate { PlayerChanged(); };
        foreach (string id in new[] { "PlayerPixels", "PlayerFullscreen", "PlayerScreenshots" }) {
            Find<CheckBox>(id).Checked += delegate { PlayerChanged(); };
            Find<CheckBox>(id).Unchecked += delegate { PlayerChanged(); };
        }
    }

    private async Task ReadPlayer(Json row) {
        string path = Get(row, "path");
        var result = await Query("hub", "player", path, "--images");
        if (closed || (page != "Library" && page != "Player")) return;
        if (Get(result, "copy") != Get(row, "copy") || Get(result, "project") != Get(row, "id", Get(row, "project")))
            throw new Exception("工程身份已变化，请返回工程库刷新。");
        if (!Yes(result, "editable")) throw new Exception("请先从内置工程新建一份自己的游戏。");
        Go("Player");
        LoadPlayer(result);
        Note(studios.ContainsKey(path) ? "请先保存工作台草稿。改动设置后请重新打开工作台。" :
            "先预览，再保存。改动不会更改工程目录或存档 ID。");
    }

    private void Choices(string name, Json source, string choices, string value) {
        var box = Find<ComboBox>(name);
        box.Items.Clear();
        foreach (Json option in Rows(source, choices)) {
            var row = new ComboBoxItem { Content = Get(option, "label"), Tag = option, ToolTip = Get(option, "note") };
            box.Items.Add(row);
            if (Get(option, "id") == value) box.SelectedItem = row;
        }
    }
    private Json SelectedOption(string name) {
        var row = Find<ComboBox>(name).SelectedItem as ComboBoxItem;
        return row == null ? null : row.Tag as Json;
    }
    private void OptionNotes() {
        Label("RendererNote").Text = Get(SelectedOption("PlayerRenderer"), "note");
        Label("TexturesNote").Text = Get(SelectedOption("PlayerTextures"), "note");
        int width, height;
        string ratio = "";
        if (Int32.TryParse(Field("PlayerWidth").Text, out width) && Int32.TryParse(Field("PlayerHeight").Text, out height)
                && width > 0 && height > 0 && width <= 16384 && height <= 16384) {
            int a = width, b = height;
            while (b != 0) { int t = b; b = a % b; a = t; }
            ratio = (width / a) + " ∶ " + (height / a);
        }
        Label("PlayerAspect").Text = ratio;
    }

    private void RenderPicture(Json data, bool icon) {
        var view = Find<Image>(icon ? "PlayerIcon" : "PlayerCover");
        var caption = Label(icon ? "IconName" : "CoverName");
        string path = icon ? playerIcon : playerCover;
        string encoded = Get(data, "png");
        view.Source = null;
        if (!icon) Show("PlayerNoCover", encoded.Length == 0);
        if (encoded.Length != 0) {
            using (var stream = new MemoryStream(Convert.FromBase64String(encoded))) {
                var bitmap = new BitmapImage();
                bitmap.BeginInit(); bitmap.StreamSource = stream; bitmap.CacheOption = BitmapCacheOption.OnLoad;
                bitmap.EndInit(); bitmap.Freeze();
                view.Source = bitmap;
            }
        }
        string warning = Get(data, "warning");
        caption.Text = warning.Length != 0 ? "无法预览" : path != null ? Path.GetFileName(path) :
            Yes(data, "custom") ? Get(data, "file") : icon ? "默认图标" : "默认插画";
        caption.ToolTip = warning.Length != 0 ? warning : path ?? caption.Text;
    }
    private void RenderPictures(Json result) {
        RenderPicture(Child(result, "icon"), true);
        RenderPicture(Child(result, "cover"), false);
    }
    private void RenderValues(Json data) {
        fillingPlayer = true;
        try {
            var values = Child(data, "values");
            Field("PlayerTitle").Text = Get(values, "title");
            Field("PlayerWidth").Text = Get(values, "width");
            Field("PlayerHeight").Text = Get(values, "height");
            Find<CheckBox>("PlayerPixels").IsChecked = Yes(values, "pixelArt");
            Find<CheckBox>("PlayerFullscreen").IsChecked = Yes(values, "fullscreen");
            Find<CheckBox>("PlayerScreenshots").IsChecked = Yes(values, "screenshots");
            Choices("PlayerRenderer", data, "renderers", Get(values, "windowsRenderer"));
            Choices("PlayerTextures", data, "textures", Get(values, "windowsTextures"));
            OptionNotes();
            RenderPictures(data);
        } finally { fillingPlayer = false; }
    }
    private void LoadPlayer(Json data) {
        playerSource = data;
        playerIcon = playerCover = null;
        RenderValues(data);
        Label("PlayerSource").Text = CompactPath(Get(data, "path"));
        Label("PlayerSource").ToolTip = Get(data, "path");
        Label("PlayerIdentity").Text = "存档 ID    " + Get(data, "project");
        Label("PlayerIdentity").ToolTip = Label("PlayerIdentity").Text + "    ·    更名不影响已有存档";
        Find<FrameworkElement>("PlayerFields").IsEnabled = true;
        Show("UndoPlayer", Get(data, "lastReceipt").Length != 0);
        PlayerChanged();
        Find<ScrollViewer>("PlayerScroll").ScrollToTop();
    }
    private async void SelectPicture(bool icon) {
        try {
            var picker = new OpenFileDialog {
                Title = icon ? "选择作品图标原图" : "选择工程库封面原图",
                Filter = icon ? "图片文件|*.png;*.jpg;*.jpeg;*.ico" : "图片文件|*.png;*.jpg;*.jpeg",
                InitialDirectory = Get(playerSource, "path")
            };
            if (picker.ShowDialog(window) != true) return;
            await Work(() => PreviewPicture(icon, picker.FileName), "正在生成预览图…");
        } catch (Exception ex) { Error(ex); }
    }
    private async Task PreviewPicture(bool icon, string file) {
        string previous = icon ? playerIcon : playerCover;
        if (icon) playerIcon = file;
        else playerCover = file;
        PlayerChanged();
        try { await PreviewPlayer(false); }
        catch {
            if (icon) playerIcon = previous;
            else playerCover = previous;
            PlayerChanged();
            throw;
        }
    }

    private List<string> PlayerOptions() {
        var values = Child(playerSource, "values");
        var options = new List<string>();
        Action<string, string, string> add = (field, flag, value) => {
            if (Get(values, field) != value) options.Add("--" + flag + "=" + value);
        };
        add("title", "title", Field("PlayerTitle").Text);
        add("width", "width", Field("PlayerWidth").Text);
        add("height", "height", Field("PlayerHeight").Text);
        add("windowsRenderer", "renderer", Get(SelectedOption("PlayerRenderer"), "id"));
        add("windowsTextures", "textures", Get(SelectedOption("PlayerTextures"), "id"));
        Action<string, string, string> toggle = (field, flag, id) => {
            bool value = Find<CheckBox>(id).IsChecked == true;
            if (Yes(values, field) != value) options.Add("--" + flag + (value ? "=on" : "=off"));
        };
        toggle("pixelArt", "pixel-art", "PlayerPixels");
        toggle("fullscreen", "fullscreen", "PlayerFullscreen");
        toggle("screenshots", "screenshots", "PlayerScreenshots");
        if (playerIcon != null) options.Add("--icon=" + playerIcon);
        if (playerCover != null) options.Add("--cover=" + playerCover);
        return options;
    }
    private void PlayerMessage(string text, string color) {
        var label = Label("PlayerChanges");
        label.Text = text;
        label.Foreground = (Brush)window.Resources[color];
    }
    private void PlayerChanged() {
        if (fillingPlayer || playerSource == null) return;
        playerApply = null;
        OptionNotes();
        bool edited = PlayerOptions().Count != 0;
        Btn("SavePlayer").Content = "预览改动";
        Btn("SavePlayer").IsEnabled = edited;
        Btn("UndoPlayer").IsEnabled = Btn("BuildPlayer").IsEnabled = !edited;
        PlayerMessage(edited ? "有未保存的设置。请先预览改动，离开此页会放弃修改。" :
            "设置写入当前工程。保存后，请重新打开工作台，并重新构建玩家包。", edited ? "Gold" : "Dim");
    }
    private string DescribeChange(Json row) {
        string field = Get(row, "field"), label = Get(row, "label");
        if (field == "cover.png" || field == "assets/icon.ico")
            return label + (Get(row, "after").Length == 0 ? "恢复默认" : "已更换");
        Func<string, string> display = key => {
            object value;
            if (row.TryGetValue(key, out value) && value is bool) return (bool)value ? "开" : "关";
            string id = Get(row, key);
            if (field == "windowsRenderer" || field == "windowsTextures") {
                var options = Rows(playerSource, field == "windowsRenderer" ? "renderers" : "textures");
                return Get(options.FirstOrDefault(x => Get(x, "id") == id), "label", id);
            }
            return id;
        };
        return label + "  " + display("before") + " → " + display("after");
    }
    private async Task PreviewPlayer(bool undo) {
        var args = new List<string> { "hub", "player", Get(playerSource, "path"), "--images",
            "--expect", Get(playerSource, "revision") };
        if (undo) args.Add("--undo=" + Get(playerSource, "lastReceipt"));
        else args.AddRange(PlayerOptions());
        var result = await Query(args.ToArray());
        if (closed || page != "Player") return;
        string token = Get(result, "token");
        if (token.Length == 0) {
            LoadPlayer(result);
            Note("与当前保存的设置相同。");
            return;
        }
        args.Add("--apply=" + token);
        playerApply = args.ToArray();
        if (undo) RenderValues(result);
        else RenderPictures(result);
        Find<FrameworkElement>("PlayerFields").IsEnabled = !undo;
        Btn("UndoPlayer").IsEnabled = Btn("BuildPlayer").IsEnabled = false;
        Btn("SavePlayer").Content = undo ? "确认撤销" : "保存改动";
        Btn("SavePlayer").IsEnabled = true;
        PlayerMessage(String.Join("    ·    ", Rows(result, "changes").Select(DescribeChange)), "Mint");
        Note(undo ? "确认后恢复上次保存前的设置。点「重新读取」取消。" : "请核对改动。确认保存后，可撤销上次操作。");
    }
    private async Task ApplyPlayer() {
        var result = await Query(playerApply);
        if (closed) return;
        string path = Get(result, "path");
        int index = projects.FindIndex(r => Same(r.Folder, path));
        if (index >= 0) {
            var data = new Json(projects[index].Data);
            data["title"] = Get(Child(result, "values"), "title");
            if (Yes(Child(result, "cover"), "custom")) data["cover"] = Path.Combine(path, "cover.png");
            else data.Remove("cover");
            projects[index] = GameRow(data);
            Find<Image>("Cover").Tag = "refresh";
            ShowGames(path);
            if (!Same(SelectedPath(), path)) Field("Search").Clear();
            if (!Same(SelectedPath(), path)) ShowGames(path);
        }
        if (page != "Player") return;
        LoadPlayer(result);
        PlayerMessage("已保存。重新打开工作台即可使用新设置，已导出的游戏包保持原样。", "Mint");
        Note("已保存原稿备份。", false, Get(result, "backup"));
    }
}
