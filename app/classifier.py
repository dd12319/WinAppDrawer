"""本地规则自动分类（需求文档第十四章的五级判断，第一版落四级）。

第一层：程序名称
第二层：安装路径
第三层：软件厂商
第四层：程序类型（exe 文件描述 / 产品名）
第五层（AI）预留：interface 保持不变，后续可插入模型调用。

规则表是数据，不是代码逻辑 —— 想加软件只要往 _RULES 里加一行。
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from .db import CATEGORY_OTHER

# 分类优先顺序，用于同分时裁决（越靠前越优先）
CATEGORY_PRIORITY: list[str] = [
    "AI",
    "浏览器",
    "开发",
    "办公",
    "设计",
    "社交",
    "娱乐",
    "系统工具",
    CATEGORY_OTHER,
]

# 五层匹配权重：名称远远最重要，开始菜单分组只是很弱的旁证，路径最弱。
# 「分组」权重给得低，是因为「Windows 管理工具」这种分组会污染判断。
LAYER_WEIGHT = {
    "name": 100.0,
    "description": 22.0,
    "company": 16.0,
    "path": 6.0,
    "group": 5.0,
}
MIN_SCORE = 6.0

_RULES: dict[str, list[str]] = {
    "办公": [
        "word", "excel", "powerpoint", "onenote", "outlook", "office", "wps",
        "acrobat", "pdf", "foxit", "福昕", "nitro", "pdf24", "sumatrapdf",
        "notion", "evernote", "印象笔记", "有道云笔记", "语雀", "石墨", "腾讯文档",
        "obsidian", "typora", "marktext", "flowus", "幕布", "xmind", "mindmaster",
        "亿图", "edraw", "libreoffice", "openoffice", "onlyoffice", "记事本",
        "notepad", "写字板", "wordpad", "有道词典", "欧路词典", "翻译", "translate",
        "adobe acrobat", "drawboard", "goodnotes", "calibre", "zotero", "endnote",
        "mendeley", "cajviewer", "超星", "福昕pdf", "金山", "kdocs", "wpspdf",
    ],
    "浏览器": [
        "chrome", "google chrome", "edge", "microsoft edge", "firefox", "arc",
        "brave", "opera", "vivaldi", "chromium", "iexplore", "internet explorer",
        "360浏览器", "360se", "qq浏览器", "qqbrowser", "搜狗浏览器", "sogou explorer",
        "uc浏览器", "ucbrowser", "夸克", "quark", "maxthon", "遨游", "世界之窗",
        "the world", "115浏览器", "猎豹浏览器", "liebao", "tor browser", "waterfox",
        "librewolf", "palemoon", "safari", "yandex", "slimjet",
    ],
    "AI": [
        "chatgpt", "openai", "gpt", "claude", "anthropic", "gemini", "deepseek",
        "cursor", "copilot", "codex", "ollama", "lm studio", "lmstudio", "comfyui",
        "stable diffusion", "webui", "midjourney", "perplexity", "grok", "poe",
        "qwen", "chatglm", "智谱", "通义", "通义千问", "文心一言", "文心", "豆包",
        "kimi", "讯飞星火", "星火", "混元", "即梦", "可灵", "sora", "llama",
        "jan", "anythingllm", "msty", "dify", "langchain", "n8n", "trae",
        "windsurf", "continue", "claude code", "chatbox", "cherry studio",
        "cherrystudio", "lobehub", "nextchat", "open-webui", "textgen", "kobold",
        "vllm", "gpt4all", "mlx", "通义灵码", "codegeex", "豆包ai", "扣子", "coze",
        "nano banana", "hailuo", "海螺", "vidu", "runway", "pika",
    ],
    "开发": [
        "visual studio", "vs code", "vscode", "code", "pycharm", "intellij",
        "webstorm", "goland", "clion", "rider", "phpstorm", "datagrip", "idea",
        "android studio", "eclipse", "sublime", "notepad++", "atom", "neovim",
        "vim", "emacs", "git", "github", "gitlab", "sourcetree", "tortoisegit",
        "tortoisesvn", "svn", "docker", "node", "nodejs", "npm", "yarn", "pnpm",
        "python", "anaconda", "conda", "jupyter", "spyder", "rstudio", "matlab",
        "postman", "insomnia", "apifox", "dbeaver", "navicat", "sql server",
        "ssms", "mysql", "redis", "mongodb", "xshell", "xftp", "putty",
        "mobaxterm", "finalshell", "termius", "windows terminal", "powershell",
        "cmd", "wsl", "ubuntu", "debian", "hyper", "cmake", "unity", "unreal",
        "xampp", "wamp", "apache", "nginx", "jenkins", "keil", "arduino",
        "platformio", "labview", "ida", "x64dbg", "ollydbg", "wireshark",
        "fiddler", "charles", "burp", "dev-c++", "codelite", "qt creator",
        "netbeans", "kali", "virtual", "colab", "source", "代码", "programming",
        "sublimetext", "zed", "helix", "fleet", "goland", "clang", "gcc",
    ],
    "设计": [
        "photoshop", "illustrator", "indesign", "lightroom", "premiere",
        "after effects", "adobe", "figma", "sketch", "adobe xd", "blender",
        "cinema 4d", "c4d", "3ds max", "maya", "zbrush", "coreldraw", "corel",
        "剪映", "capcut", "davinci", "达芬奇", "美图", "光影魔术手", "canva",
        "可画", "axure", "inkscape", "gimp", "krita", "paint tool sai",
        "万兴", "墨刀", "即时设计", "mastergo", "稿定", "创客贴", "audacity",
        "会声会影", "vegas", "affinity", "procreate", "paint.net", "photoscape",
        "snapseed", "pixso", "mockplus", "sketchup", "lumion", "autocad",
        "solidworks", "revit", "catia", "rhino", "rhinoceros", "keyshot",
        "marvelous designer", "substance", "houdini", "vue", "daz",
        "画图", "mspaint", "paint 3d", "3d 画图", "截图与草图",
    ],
    "社交": [
        "微信", "wechat", "weixin", "qq", "tim", "telegram", "discord",
        "whatsapp", "zoom", "腾讯会议", "dingtalk", "钉钉", "feishu", "飞书",
        "lark", "skype", "line", "slack", "teams", "企业微信", "wecom",
        "微博", "weibo", "知乎", "xiaohongshu", "小红书", "douyin", "陌陌",
        "探探", "soul", "kook", "yy语音", "yy", "钉钉会议", "voov", "企业号",
        "邮箱", "mail", "foxmail", "thunderbird", "outlook express",
    ],
    "娱乐": [
        "steam", "epic games", "epicgames", "battle.net", "blizzard", "uplay",
        "ubisoft", "gog galaxy", "wegame", "riot", "minecraft", "原神",
        "genshin", "英雄联盟", "league of legends", "网易云音乐", "qq音乐",
        "cloudmusic", "spotify", "酷狗", "kugou", "酷我", "kuwo", "虾米",
        "potplayer", "vlc", "mpv", "爱奇艺", "iqiyi", "腾讯视频", "youku",
        "优酷", "bilibili", "哔哩哔哩", "抖音", "tiktok", "快手", "kuaishou",
        "kodi", "暴风影音", "迅雷", "thunder", "qbittorrent", "utorrent",
        "芒果tv", "netflix", "foobar2000", "aimp", "游戏", "game", "gameloop",
        "riot client", "gog", "itch", "gamemaker", "欢乐斗地主", "穿越火线",
        "crossfire", "天涯明月刀", "绝地求生", "pubg", "永劫无间", "崩坏",
        "鸣潮", "wuthering", "崩铁", "星穹铁道", "蛋仔", "光遇", "roblox",
        "音乐", "music", "影音", "播放器", "player", "视频",
    ],
    "系统工具": [
        "7-zip", "7zip", "winrar", "winzip", "bandizip", "360压缩",
        "好压", "2345好压", "快压", "peazip", "ccleaner", "火绒", "huorong",
        "360安全卫士", "360安全", "腾讯电脑管家", "电脑管家", "金山毒霸",
        "defender", "鲁大师", "优化大师", "crystaldiskinfo", "crystaldiskmark",
        "diskgenius", "分区助手", "aomei", "傲梅", "defraggler", "everything",
        "listary", "utools", "quicklook", "snipaste", "snapaste", "截图工具",
        "录屏", "obs studio", "bandicam", "sharex", "teamviewer", "anydesk",
        "向日葵", "sunlogin", "todesk", "rustdesk", "远程桌面连接",
        "vmware", "virtualbox", "sandboxie", "geek uninstaller",
        "revo uninstaller", "iobit", "advanced systemcare", "驱动",
        "drivergenius", "驱动精灵", "驱动人生", "nvidia", "realtek",
        "搜狗输入法", "qq输入法", "讯飞输入法", "百度输入法", "微软拼音",
        "小狼毫", "rime", "weasel", "注册表编辑器", "任务管理器",
        "控制面板", "磁盘管理", "磁盘清理", "事件查看器", "性能监视器",
        "系统配置", "系统信息", "资源监视器", "服务", "任务计划程序",
        "组件服务", "字符映射表", "步骤记录器", "远程桌面",
        "event viewer", "performance monitor", "resource monitor",
        "task manager", "task scheduler", "disk cleanup", "disk management",
        "registry editor", "computer management", "component services",
        "system configuration", "system information", "recoverydrive",
        "character map", "steps recorder", "memory diagnostics",
        "windows defender firewall", "dfrgui", "msconfig", "iscsi",
        "odbc data", "windows 工具", "powertoys", "power toys", "autoruns",
        "process explorer", "bleachbit", "wiztree", "treesize", "rufus",
        "ventoy", "etcher", "360压缩", "解压缩", "压缩软件",
        "计算器", "calculator", "剪切板", "便笺", "getting started",
    ],
}


@dataclass
class ClassifyResult:
    category: str
    score: float
    reason: str


def _haystacks(
    name: str, path: str, company: str, description: str, group: str = ""
) -> dict[str, str]:
    directory = os.path.dirname(path or "")
    return {
        "name": (name or "").lower(),
        "path": f"{directory}\n{path or ''}".lower(),
        "company": (company or "").lower(),
        "description": (description or "").lower(),
        "group": (group or "").lower(),
    }


def classify(
    name: str,
    path: str = "",
    company: str = "",
    description: str = "",
    group: str = "",
) -> ClassifyResult:
    """给一个软件判定分类。无法判断时返回「其他」。"""
    hay = _haystacks(name, path, company, description, group)
    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}

    for category, keywords in _RULES.items():
        total = 0.0
        hits: list[str] = []
        for kw in keywords:
            k = kw.lower()
            for layer, weight in LAYER_WEIGHT.items():
                if k and k in hay[layer]:
                    # 关键词越长越具体，微调分数避免 "qq" 压过 "qq音乐"
                    total += weight + min(len(k), 24) * 0.5
                    hits.append(f"{layer}:{kw}")
                    break  # 同一关键词只按最好的那一层计分
        if total > 0:
            scores[category] = total
            reasons[category] = hits

    if not scores:
        return ClassifyResult(CATEGORY_OTHER, 0.0, "无规则命中")

    order = {c: i for i, c in enumerate(CATEGORY_PRIORITY)}
    best = max(
        scores.items(),
        key=lambda kv: (kv[1], -order.get(kv[0], 999)),
    )
    category, score = best
    if score < MIN_SCORE:
        return ClassifyResult(CATEGORY_OTHER, score, "分数低于阈值")
    return ClassifyResult(category, score, ", ".join(reasons[category][:4]))


def classify_many(apps) -> dict[int, ClassifyResult]:
    return {
        a.id: classify(a.name, a.path, a.company, a.description) for a in apps
    }
