<p align="center"><img src="tidisle/assets/tidisle-256.png" width="96" alt="Tidisle 图标"></p>

# Tidisle · Windows 液态灵动岛

贴在屏幕边缘的液态毛玻璃胶囊，悬停弹性展开。Windows 10 / 11，Python + PySide6。

<p align="center"><img src="docs/home.png" width="720"></p>

## Windows 安装与卸载

Windows 10 / 11 x64 用户可在 [GitHub Releases](https://github.com/jeebry78/tidisle/releases) 获取 `tidisle-版本号-windows-x64-setup.exe`，或使用 `packaging/build_installer.py` 本地构建。安装包自带 Python 和运行依赖。安装完成后从开始菜单启动 Tidisle，实时字幕的语音模型在首次使用时下载。

安装目录根部有 **`Tidisle.exe`**，可以直接双击启动；开始菜单里也有 Tidisle 快捷方式。开机自启与更新后的自动重启都使用这个入口。

卸载时先从托盘右键菜单退出 Tidisle，再打开 Windows「设置 → 应用 → 已安装的应用」（Windows 10 为「应用和功能」），找到 Tidisle，选择「卸载」。安装目录内的 `config.json`、`data` 和 `models` 会保留，方便重装后继续使用。默认目录是 `%LOCALAPPDATA%\Programs\Tidisle`。

### 从源码运行

1. 安装 **Python 3.10 或更新版本**：<https://www.python.org/downloads/windows/>
   （安装时勾选 **Add python.exe to PATH**）
2. 下载本项目源码并解压，或执行 `git clone https://github.com/jeebry78/tidisle.git`。
   路径里最好不要有特殊字符。
3. 双击 **`setup.bat`**：自动创建 `.venv`、补齐 pip、安装依赖（PyPI 连不上时自动改用清华镜像），需要几分钟。
4. 双击 **`tidisle.vbs`** 启动。还没运行过 `setup.bat` 时，它会提示并帮你运行。

开机自启：在 Tidisle 的「设置」窗口中开启。

卸载源码版时，先取消「开机自启」并从托盘退出。如果要保留设置、单词本或模型，先备份 `config.json`、`data` 和 `models`，然后删除解压出的项目文件夹。

## 功能

- **液态外形**：与屏幕边缘以表面张力相连；按住拖动会拉丝、断开，松手吸附到最近的边缘
- **收起态**：时间天气 / 小形象 / 正在播放，滚轮切换；开始播放音乐时自动显示**滚动歌词**（加宽显示完整一句，右侧可直接播放 / 暂停）；实时字幕时上日语、下中文两行显示；新消息、音量提醒以动画浮现
- **极简细边**：灵动岛和桌面卡片各自独立设置。在「设置 → 灵动岛」或右键/托盘菜单勾选「收起时显示极简细边」，只影响主灵动岛；在「设置 → 桌面卡片」或桌面卡片的右键/托盘「桌面卡片」子菜单勾选，只影响桌面卡片。开启后收起时对应的岛只保留屏幕边缘的 4 个逻辑像素细条；使用「悬停展开」时，移到细边展开，移开自动收回。拖动时恢复成正常胶囊。旧版本共用的设置会在首次加载时复制给桌面卡片，之后两边互不影响。
- **桌面卡片**：桌面上常驻的液态玻璃收纳小岛；平时以小岛形态显示，鼠标移上去展开成卡片，移开自动收回。从展开卡片或细边开始拖动时，会先收成小胶囊跟随鼠标。小岛和展开后的卡片都像灵动岛一样以表面张力贴着屏幕边缘：拖动时液桥会拉长、收腰、断开并在边缘留下缩回的小液滴，松手后带弹簧回弹和瞬间挤压感吸附到最近的屏幕边缘（上下左右），位置会记住（支持跨屏，重启后恢复）。吸附在左右两侧时小胶囊会旋成竖向，上下两侧保持横向。**从桌面直接拖入文件、文件夹或快捷方式时会移入卡片自己的收纳目录（`data/desktop_card_items`），桌面上的原项目不再保留；通过「添加文件/文件夹」对话框选择的项目仍只保存路径引用。**这个区别只按操作方式判断，之前已经加入的引用不会自动移动；想收纳它们，从桌面直接把它们再次拖进卡片即可。单击打开，右键可复制路径、在资源管理器中显示或从卡片移除；也可以把卡片里的项目拖出副本。移除或清空只清除卡片记录，不会删除已收纳的文件。
- **底部 Dock**：桌面底部居中的液态玻璃快捷栏；默认固定了系统「回收站」、文件资源管理器 和 Microsoft Edge，已有配置会在首次启动时自动补齐这三项（之后手动移除不会再加回）。固定应用可在「设置 → 底部 Dock」里添加程序或快捷方式、查看并移除，也可以直接从桌面把应用或快捷方式拖到 Dock 上固定；只加入启动项，不会移动或删除源文件。添加、移除或拖放固定都会同步到主页的「应用启动器」。默认自动隐藏，鼠标靠近屏幕底部居中区域时滑出，底部留一条极简提示；也可以切换为常驻显示。图标悬停按距离弹性放大，点击可启动应用或切到已打开的窗口，正在运行的应用下方会显示指示点。它不替代 Windows 任务栏。
- **双击桌面隐藏图标**：鼠标双击桌面空白处可切换隐藏 / 显示桌面图标，双击桌面图标本身仍正常打开应用。该手势默认开启，可在「设置 → 外观」关闭；右键/托盘菜单也提供「隐藏桌面图标 / 显示桌面图标」入口。
- **小形象**：发光双眼，跟随鼠标，靠近时随机变换表情；按压会被挤歪
- **音乐**：支持网易云音乐、QQ 音乐、Spotify 和浏览器。优先显示网易云带时间轴的歌词及翻译，未匹配到时从 LRCLIB 查找同步歌词。
- **主页**：播放控制、展开方式、可穿透、静音、实时字幕、应用启动器
- **消息**：QQ / 微信 / 邮件 提醒（读取 Windows 通知与任务栏闪烁，不读消息内容）
- **天气**：多城市，逐小时与 5 天预报（默认 Open-Meteo，无需 Key）
- **控制**：音量、亮度、WLAN、蓝牙（不读取 Wi-Fi 名称，因此不会触发 Windows 的位置访问）；检测到 Clash Verge 时显示代理控制
- **剪贴板**：最近 10 条文字 / 图片，点击复制
- **翻译**：日译中；实时字幕（系统声音 → 日语识别 → 翻译），滚轮上翻查看历史，点词查词，加入单词本并同步到 Anki
- **主题**：深色 / 浅色 / 胭脂撞色 / 晴空渐变
- **设置窗口**：展开灵动岛后点击右上角的齿轮，打开独立的液态玻璃设置窗口；右键菜单顶部也新增了「设置…」入口
- **自动更新**：启动后自动检查 [jeebry78/tidisle Releases](https://github.com/jeebry78/tidisle/releases)；有更新时弹出跟随主题的更新窗口，显示版本、日期和更新内容，并在「设置 → 更新」中提供下载 / 重启安装按钮与更新日志

操作：悬停展开（停在上次看的页面），鼠标离开收起；**双击**灵动岛切换「长关」（不再自动展开）；展开时点击右上角齿轮直接打开独立设置窗口；右键打开完整菜单（设置…、主题、展开方式、可穿透、编辑配置等）。

- **跨屏拖动**：从收起的胶囊或展开后的导航栏空白处按住拖动，在目标显示器上松手。灵动岛记住显示器、吸附边和位置。
- **显示页面**：在设置窗口的「页面显示」中勾选，也可从右键菜单或托盘菜单的「显示页面」进入。
- **桌面卡片**：默认竖向吸附在灵动岛所在显示器的右侧中央。按住小岛或在展开后按住标题栏拖动，拖动时卡片会收成胶囊跟随鼠标，松手后带弹簧回弹地吸附到最近的屏幕边缘；贴左右边自动转为竖向，贴上下边保持横向；悬停小岛展开。右键空白处可添加文件/文件夹、清空卡片（只清引用）或打开卡片设置；右键/托盘菜单的「桌面卡片」子菜单可显示/隐藏卡片，或让卡片回到右侧中央。
- **底部 Dock**：在设置窗口的「底部 Dock」里管理固定应用，也可切换显示开关与自动隐藏；右键/托盘菜单的「底部 Dock」子菜单也提供快捷开关。从桌面把程序或快捷方式拖到 Dock 上也能直接固定（只加入启动项，不移动源文件）。鼠标移到图标上会放大并显示名称，点击即可启动或聚焦应用；右键 Dock 可打开 Dock 设置。
- **唤醒窗口**：右键托盘图标，选择「唤醒灵动岛」或在「唤醒应用窗口」里选择任务栏窗口。已缩到托盘的应用可在 `apps.restore_hotkey` 配置进程名和该应用的显示窗口热键。

## 设置窗口

展开灵动岛后点击右上角齿轮即可打开独立设置窗口。开启可穿透后，可通过 **右键灵动岛 →「设置…」** 或托盘菜单进入；原右键菜单完整保留，仅在顶部新增「设置…」一项。

<p align="center"><img src="docs/settings.webp" width="760"></p>

- **外观**：自动、浅色、深色、胭脂、晴空；双击桌面隐藏图标开关
- **灵动岛**：展开方式、可穿透、参与截图、全屏时隐藏、收起时显示极简细边（仅主灵动岛）
- **页面显示**：选择导航栏中显示的标签页
- **桌面卡片**：显示开关、收起时显示极简细边（仅桌面卡片）、拖动与边缘吸附说明、「回到右侧中央」、添加文件、添加文件夹、清空卡片（只清除卡片记录，不删除已收纳的文件）
- **底部 Dock**：显示开关、自动隐藏 / 常驻显示切换、固定应用的添加与移除（同步更新主页应用启动器）；默认包含回收站、文件资源管理器、Microsoft Edge，也支持从桌面拖入固定
- **系统**：开机自启、打开数据目录、编辑配置文件、重新加载配置
- **更新**：检查更新、自动检查 / 自动下载开关、下载进度、版本日期与更新内容；下方直接显示更新日志（版本、日期、更新内容）

所有修改即时生效并写回 `config.json`；再次打开窗口或从其他入口修改设置后，窗口会自动同步当前状态。

桌面卡片的吸附边和悬停节奏可在 `config.json` 中调整；`edge` 为吸附的屏幕边缘（`top` / `bottom` / `left` / `right`），`pos` 是沿这条边的 0–1 位置，拖动后会自动写回；`screen_name` 记住显示器：

```json
"desktop_card": {
  "enabled": true,
  "screen": 0,
  "screen_name": "",
  "edge": "right",
  "pos": 0.5,
  "hover_expand_ms": 110,
  "collapse_delay_ms": 260,
  "edge_strip": false
}
```

Dock 的显示方式和收起延迟可在 `config.json` 的 `dock` 中调整：

```json
"dock": {
  "enabled": true,
  "auto_hide": true,
  "hide_delay_ms": 360,
  "screen_name": "",
  "default_apps_seeded": true
}
```

桌面图标双击手势可在 `config.json` 的 `desktop` 中控制：

```json
"desktop": {
  "double_click_hide_icons": true
}
```

## 自动更新与发布

Tidisle 的更新源固定为 `jeebry78/tidisle` 的 GitHub Releases：

- 启动后自动检查一次，默认每 6 小时再检查（`update.check_interval_h`）。
- 启动自动检查发现新版本时，会弹出跟随当前主题的更新窗口，显示版本、日期和更新内容；可以选择「稍后」、「下载更新」，下载校验后再选择「重启并安装」。
- 默认只检查、不自动下载。点击更新窗口或 **设置 → 更新** 中的「下载更新」后才会下载；也可以在设置或 `config.json` 中开启 `update.auto_download`，让它在后台自动下载，安装仍需要确认。
- 安装包通过 Release 中的 `SHA256SUMS.txt` 校验 SHA-256，校验通过前不会安装；校验失败会删除下载文件。
- 点击「重启并安装」后，Tidisle 会保存配置并退出，后台静默运行安装包，安装成功后自动重新启动。安装和升级不会删除 `config.json`、`data` 和 `models`。
- 更新页下方直接显示更新日志，列出各版本的版本号、日期与更新内容。日志来自根目录 [CHANGELOG.md](CHANGELOG.md)，格式为 `## v版本号 · 日期` 加更新条目。
- 源码运行时只检查更新、显示更新日志和打开发布页面，不会自动覆盖开发目录；自动下载与自动安装只在安装版（存在 `runtime\pythonw.exe`）中启用。

可在 `config.json` 中调整：

```json
"update": {
  "auto_check": true,
  "auto_download": false,
  "check_interval_h": 6
}
```

### 发布新版本

1. 更新 `tidisle/version.py` 的 `__version__`，并在 [CHANGELOG.md](CHANGELOG.md) 顶部添加相同版本号的日期和更新内容。
2. 提交并推送代码，然后创建并推送对应标签，例如 `v1.0.0`。
3. 标签推送后，[.github/workflows/release.yml](.github/workflows/release.yml) 会在 Windows runner 上构建安装包、生成 `SHA256SUMS.txt` 和源码压缩包，并创建带更新说明的 GitHub Release。已安装的旧版本随后会自动发现新版本；开启自动下载时会在后台下载，否则在更新窗口或设置页等待用户确认。

推送的标签必须与 `tidisle/version.py` 一致，否则发布流程会中止。更新只接受比当前版本更高的正式版。

本地构建安装包需要 Windows x64、Python 3.12 x64、`uv`、Inno Setup 6，以及 Windows 自带的 .NET Framework 4.x `csc.exe`（用于生成安装根目录的 `Tidisle.exe` 启动器）。

版本规则：当前版本为 **1.0.0**。修复、文案、图标和界面细节属于小更新，最后一位加 1，满 10 向前一位进位（`1.0.9 → 1.1.0`，`1.9.9 → 2.0.0`）；新增独立功能模块、明显改变使用方式的功能或重要架构调整属于大更新，直接把主版本加 1 并清零后两位（`1.x.x → 2.0.0`）。每个版本都要在 [CHANGELOG.md](CHANGELOG.md) 记录版本、日期和更新内容。

## 可选设置

配置文件是 `config.json`（首次启动自动生成；可在设置窗口的「系统」中编辑并重新加载，也可右键灵动岛 → 编辑配置 / 重新加载配置）。

| 功能 | 需要什么 |
| --- | --- |
| 翻译、实时字幕的中文翻译 | DeepSeek API Key → `translate.api_key` |
| 实时字幕的日语识别 | 无需设置：第一次点「开始聆听」会自动下载识别模型（约 630 MB，可断点续传，连不上 Hugging Face 时自动改用 hf-mirror 镜像） |
| 点词查词的词典 | 在安装目录运行 `.\runtime\python.exe scripts\download_models.py --dict`；源码版使用 `.\.venv\Scripts\python.exe scripts\download_models.py --dict` |
| 天气用 OpenWeather | `weather.api_key`（留空则使用 Open-Meteo） |
| 邮件未读提醒（不开 Thunderbird） | `mail.imap` 里填 IMAP 授权码 |
| 同步到 Anki | 安装 Anki 插件 AnkiConnect |

## 常见问题

- **双击 vbs 报错 80070002 / 没反应 / No module named 'PySide6'**：依赖没装进 `.venv`，运行 `setup.bat`（不要用全局的 `pip install`）；还不行就删掉 `.venv` 文件夹再运行一次。日志在 `data\tidisle.log`。
- **实时字幕没反应**：第一次使用要先下载模型，按钮旁会显示下载进度；下载失败时检查网络 / 代理后再点一次，会接着下载。没有填 DeepSeek Key 时只显示日语、不翻译。
- **setup.bat 提示找不到 Python**：装 Python 时没勾选 Add to PATH；重新运行安装程序选 Modify 勾上即可。
- **没显示正在播放 / 没有歌词**：网易云无需设置（读取它的本地日志）；QQ 音乐需在 设置 → 常规设置 中勾选「显示系统媒体传输控制(SMTC)」。没有接入系统媒体控件的播放器，播放按钮会改发键盘媒体键。同步歌词取决于网易云和 LRCLIB 是否收录了匹配版本。
- **不想自动切到音乐 / 不要歌词**：`config.json → media.auto_show` / `media.lyrics` 改为 false。
- **蓝牙磁贴是灰色**：电脑没有蓝牙适配器或驱动不支持系统开关，点击会打开系统蓝牙设置。
- **热键无效**：可能被其他软件占用，在 `config.json → hotkeys` 里改。
- **检查更新提示「暂未发布可用版本」**：`jeebry78/tidisle` 还没有公开 Release；推送 `v*` 标签让发布流程运行后即可检查到。
- **下载更新失败**：检查网络或 Windows 系统代理后重试；程序只安装通过 SHA-256 校验的安装包。
- **源码运行没有「重启并安装」按钮**：自动安装只在安装版中开放，源码运行时请通过更新页的「打开发布页面」下载安装包。
- **启动时没有弹出更新窗口**：只有自动检查发现更高版本时才会弹出；没有新版本、自动检查关闭或网络失败时不会弹窗。手动检查可在「设置 → 更新」进行。

## 效果图

<p align="center">
<img src="docs/compact_clock.png" height="56">&nbsp;
<img src="docs/compact_music.png" height="56">&nbsp;
<img src="docs/compact_pet.png" height="56">
</p>

<p align="center"><img src="docs/expressions.png" width="860"></p>

<p align="center"><img src="docs/subtitles.png" width="600"></p>

<p align="center">
<img src="docs/theme_light.png" width="280">
<img src="docs/theme_rouge.png" width="280">
<img src="docs/theme_sky.png" width="280">
</p>

---

实时字幕与单词本流水线移植自 [YishengTranslator-White](https://github.com/kayson-39/YishengTranslator-White)（MIT）。MIT License.

Tidisle 基于 [Wisland](https://github.com/AsamiAkito/wisland) v1.3.0（MIT，Copyright (c) 2026 wisland contributors）修改；原项目的版权与 MIT 许可声明保留在 `LICENSE` 中。
