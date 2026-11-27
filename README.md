# 炉石传说自动分卡助手（Hearthstone Auto Dust）

[![Latest Release](https://img.shields.io/github/v/release/hanxlab/hs-auto-dust?display_name=tag&style=flat-square)](https://github.com/hanxlab/hs-auto-dust/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?style=flat-square)](https://github.com/hanxlab/hs-auto-dust/releases/latest)
[![License](https://img.shields.io/github/license/hanxlab/hs-auto-dust?style=flat-square)](LICENSE)

做这个小工具的初衷很简单：我自己平时玩炉石经常缺尘，看到想玩的新卡组又合不起，可仓库里一堆用不上的狂野老卡，靠手动一张张点分解实在太折磨人了。

本来只是写给自己省事的，后来想着大概也有不少玩家有同样的烦恼，就顺手加了图形界面、打包成了开箱即用的 Windows 程序。它完全通过图像识别来模拟键鼠操作，不读取也不修改游戏内存，不需要装 Python 或写代码，下载后双击就能用。

<p align="center">
  <img src="docs/screenshot-main.png" width="420" alt="炉石传说自动分卡助手主界面" />
</p>

---

## 下载

直接下载打包好的绿色版即可（无需安装 Python）：

- **国内直链下载（推荐）**：**[hs.sylen.top](https://hs.sylen.top/)**（速度快，免折腾加速站）
- **GitHub 直链下载**：**[点击下载最新版 `HearthstoneAutoDust.exe`](https://github.com/hanxlab/hs-auto-dust/releases/latest/download/HearthstoneAutoDust.exe)**
- **历史版本 / 更新日志**：前往 **[GitHub Releases](https://github.com/hanxlab/hs-auto-dust/releases)**
- **最新开发构建**：可在 **[Actions](https://github.com/hanxlab/hs-auto-dust/actions/workflows/release.yml)** 页面下载 `HearthstoneAutoDust-Windows-x64` 产物
- **自己跑源码 / 打包**：想看代码或自己编译的话，直接参考下方的「[开发者指南](#开发者指南从源码运行--打包)」

> [!TIP]
> 国内站和 GitHub Releases 均可下载，如果国内站偶尔同步稍慢，以 GitHub Releases 为准；下载后软件内也会自动提示新版本更新。

---

## 主要功能

- **开箱即用，不用自己截图**：已经内置了「分解」「确认」「免费赠送卡提示」和数字识别模板，不同分辨率和系统 DPI 缩放基本都能直接识别。
- **不挑屏幕比例**：程序会自动在炉石窗口里算好居中的 16:9 区域，16:9、16:10、21:9 带鱼屏或者任意窗口大小都能用，拖动窗口也不用重新校准。
- **落点预览 + 快速校准**：点「预览落点」可以直接在游戏画面上叠一层半透明红圈，一眼看出对没对齐；如果有点偏，跟着 5 步向导按几次 `F9` 就能校准好。
- **演练模式（只看不分）**：怕误拆的话，第一次可以先勾上「演练模式」，它只识别不点分解，先看它跑一遍心里有底再正式开始。
- **奥术之尘统计**：自动识别每张卡分出来的粉尘，跑完汇总本次收获，累计数据和历史记录都能在 `📊 结算` 页里翻看。
- **不怕游戏小改版，也能调速度**：如果以后炉石更新改了按钮样式，在 `⚙ 配置` 页里直接**框选截屏**或上传新图就能替换模板，还能一键**测试识别**，不用干等我发新版；电脑配置偏低或网络卡的话，也可以切到「稳健」速度档或微调延时。
- **防误拆与安全兜底**：
  - 同名多张卡不用关弹窗直接连着分，也支持设置单次最多分解多少张
  - 自动跳过不可分解的卡（核心系列等）和免费赠送卡
  - 遇到二次确认弹窗可自选策略：**自动点「确认」 / 自动取消并跳过 / 停在弹窗不动**
  - 自动翻页，全程盯着顶部职业栏，**一跨职业或者翻到最后一页就自动停**
  - 随时按停止键（默认 `F8`，可自定义）、切出游戏窗口、或者把鼠标甩到屏幕左上角都能立刻停下来
  - 开跑后自动缩成**置顶悬浮迷你进度条**，不挡游戏画面
  - 自动检测炉石是不是管理员权限运行的并提醒，启动时顺便静默检查新版本

---

## 怎么用

### 第 1 步：下载程序
前往 **[国内下载页 hs.sylen.top](https://hs.sylen.top/)**，或点击 **[GitHub 直链下载 `HearthstoneAutoDust.exe`](https://github.com/hanxlab/hs-auto-dust/releases/latest/download/HearthstoneAutoDust.exe)**，随便放哪个文件夹就行。

### 第 2 步：在炉石里选好要拆的范围
1. 打开炉石传说（**建议窗口化或无边框全屏**，别最小化，也别用独占全屏），进入 **「我的收藏」**。
2. 先把记牌器（比如 HDT、火石）的浮窗藏一下，免得挡住卡面、按钮或顶部职业栏。
3. 在左下角筛选器里**选好要拆的扩展包**（比如某个退环境的狂野版本），停在目标职业的第 1 页。

### 第 3 步：预览、试跑、开分
1. 双击打开 `HearthstoneAutoDust.exe`。
2. 在 `🏠 分解` 页点 **「👁 预览落点」**，看看炉石画面上的 8 个卡槽红圈、翻页箭头和顶部职业栏对没对齐（歪了就点 **「🎯 校准坐标」**，按提示按 5 次 `F9`）。
3. **第一次用建议先勾上「演练模式」**，点 **「▶ 开始自动分解」** 并在倒计时内切回炉石窗口，看它试跑一两页，确认位置和识别都准。
4. 没问题就把「演练模式」取消掉，按需填好最大分解张数和二次确认弹窗策略，点开始就能挂着分了；随时按 **`F8`**、切出游戏窗口或把鼠标甩到屏幕左上角都能安全停下。

---

## 常见问题（FAQ）

**Q1：下载的 `.exe` 被 Windows Defender 或杀毒软件提示风险？**
> 个人小项目没花钱买代码签名证书，PyInstaller 打包出来的单文件 `.exe` 很容易被 Defender 或杀软误报。代码全部开源，Release 里的 `.exe` 也是由 GitHub Actions 从公开源码自动编译生成的；如果不放心，完全可以直接拉源码运行或者自己本地打包。

**Q2：开始后鼠标能动，但游戏里点不动 / 按 F8 没反应？**
> 一般是因为战网或炉石传说开了「管理员权限」。软件顶部会自动检测并提醒你，关掉本软件后**右键 → 以管理员身份运行**就行了。

**Q3：如果以后炉石更新改了「分解」按钮样式，或者识别不准怎么办？**
> 进软件里的 `⚙ 配置` 页，点对应模板旁边的「框选截屏」或「上传图片」替换掉，再点「测试识别」看看效果就行；也可以直接在 `.exe` 同级目录的 `custom_assets` 文件夹里放 `disenchant.png` / `confirm.png` / `gift_card.png` 覆盖内置模板。

**Q4：电脑配置比较低或者网络卡顿，偶尔漏点怎么办？**
> 进 `⚙ 配置` 页，把速度档位切到 **「稳健（低配/高延迟）」**，或者手动把等待超时和翻页延时调大一点。

**Q5：非 16:9 的屏幕（比如 16:10 笔记本或 21:9 带鱼屏）能用吗？**
> 可以。程序会在炉石窗口里自动算居中的 16:9 参考框，带鱼屏左右多出来的背景会自动忽略；要是某些特别冷门的比例有点偏移，点「校准坐标」校准一次就能记住。

---

## 开发者指南（从源码运行 / 打包）

### 环境要求
- Windows 10 / 11
- Python 3.10+

### 安装依赖并启动 GUI
```bash
git clone https://github.com/hanxlab/hs-auto-dust.git
cd hs-auto-dust
pip install -r requirements.txt
python main.py
```

### 命令行模式（可选）
```bash
# 演练模式（仅识别不点击）
python auto_dust.py --dry-run

# 限制单次最大分解张数（0 表示不限）
python auto_dust.py --max-count 50

# 正式运行
python auto_dust.py
```

### 本地打包单文件 `.exe`
```bash
pip install pyinstaller
pyinstaller --clean build.spec
```
产物位于 `dist/HearthstoneAutoDust.exe`。推送 `v*` 标签（如 `git tag v1.0.0 && git push origin v1.0.0`）后，GitHub Actions 会自动编译并发布到 Releases。

### 项目结构
```text
├── main.py                  # GUI 启动入口
├── auto_dust.py             # CLI 命令行入口
├── build.spec               # PyInstaller 单文件打包配置
├── requirements.txt         # Python 依赖列表
├── core/
│   ├── config.py            # 配置项、速度预设、统计与持久化
│   ├── engine.py            # 自动分解核心状态机与防误拆逻辑
│   ├── vision.py            # OpenCV 多尺度模板匹配与奥术之尘数字识别
│   ├── window.py            # Win32 窗口定位、DPI 适配与权限检测
│   ├── paths.py             # 资源/自定义模板/日志路径管理
│   └── version.py           # 版本号与 GitHub Releases 更新检查
├── ui/
│   ├── app.py               # 主界面与悬浮迷你进度条
│   ├── config_view.py       # 模板管理与高级参数配置页
│   ├── support_view.py      # 结算统计页与赞赏支持页
│   ├── tips_view.py         # 首次温馨提示与使用说明页
│   ├── calibrate_wizard.py  # 5 步图形坐标校准向导
│   ├── overlay.py           # 落点预览与识别高亮透明浮层
│   ├── snip_tool.py         # 屏幕框选截图工具
│   └── theme.py             # 暗色主题与通用组件
├── assets/
│   ├── app_icon.ico         # 应用图标
│   ├── templates/           # 内置中文按钮与数字识别模板
│   └── qr/                  # 赞赏与联系二维码
└── .github/workflows/
    └── release.yml          # GitHub Actions 自动编译与发布工作流
```

---

## 赞赏支持与联系我

这个工具完全免费开源。如果帮你省下了不少手动拆卡的时间，欢迎请我喝杯奶茶；用起来遇到什么 bug 或者有想要的功能，也可以扫码找我或者直接在 [Issues](https://github.com/hanxlab/hs-auto-dust/issues) 留言：

| 微信赞赏 | 支付宝赞赏 | 联系我（微信） |
| :---: | :---: | :---: |
| <img src="assets/qr/wechat_pay.png" width="160" alt="微信赞赏" /> | <img src="assets/qr/alipay.png" width="160" alt="支付宝赞赏" /> | <img src="assets/qr/wechat_contact.png" width="160" alt="联系我" /> |

---

## 免责声明

本项目仅供学习交流，采用纯图像识别与键鼠模拟实现，**不读取游戏内存、不修改任何游戏文件**。自动化工具仍存在一定账号风险，请自行评估并谨慎使用。本项目基于 [MIT License](LICENSE) 开源。
