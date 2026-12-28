"""Local evidence and bounded per-round comparisons. No model text is trusted as markup."""

from html import escape
import json
import zlib

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    QSizePolicy,
)

import changes


def section(parent):
    box = QVBoxLayout(parent)
    box.setContentsMargins(16, 12, 16, 12)
    bar = QHBoxLayout()
    box.addLayout(bar)
    viewer = QTextBrowser()
    viewer.setOpenLinks(False)
    viewer.setMinimumHeight(125)
    box.addWidget(viewer, 1)
    return bar, viewer


def fill(combo, items, previous=None):
    combo.blockSignals(True)
    combo.clear()
    for title, value in items:
        combo.addItem(title, value)
    combo.setCurrentIndex(max(0, combo.findData(previous)))
    combo.blockSignals(False)


def empty(title, detail):
    return f'<p style="margin-top:20px;color:#213753;font-size:13pt"><b>{title}</b></p><p style="color:#56687d">{detail}</p>'


class Evidence(QWidget):
    def __init__(self):
        super().__init__()
        bar, self.text = section(self)
        bar.addWidget(QLabel("本机独立验收"))
        self.details = QPushButton("版本与指纹")
        self.details.setObjectName("quiet")
        self.details.setCheckable(True)
        self.details.toggled.connect(self.render)
        bar.addStretch()
        self.round = QComboBox()
        bar.addWidget(self.details)
        bar.addWidget(self.round)
        self.round.currentIndexChanged.connect(self.render)
        self.text.setAccessibleName("本机测试证据")
        self.uid = None

    def load(self, db, j, status):
        uid = j["uid"]
        rows = db.execute(
            "select step,result from checks where uid=? order by step desc", (uid,)
        )
        self.records = dict(rows)
        self.stale = {
            s
            for (s,) in db.execute(
                "select step from activity where uid=? and kind='stale'", (uid,)
            )
        }
        previous = (
            self.round.currentData()
            if uid == self.uid and self.round.count() == len(self.records)
            else None
        )
        self.uid = uid
        self.status = status
        fill(self.round, [(f"第 {s // 3 + 1} 轮", s) for s in self.records], previous)
        self.round.setVisible(bool(self.records))
        self.details.setVisible(bool(self.records))
        if j["demo"]:
            self.text.setHtml(
                empty("这是本机演示", "没有运行项目测试，也没有调用模型。")
            )
        elif not self.records:
            self.text.setHtml(
                empty(
                    "尚无测试证据",
                    "到达验收阶段后将在临时副本测试。"
                    if j.get("pinned") and status == "运行中"
                    else "本次没有可核验的测试记录。模型的完成报告不能代替本机测试。",
                )
            )
        else:
            self.render()

    def verdict(self, step):
        if step in self.stale:
            return ("warn", "证据失效", "")
        try:
            row = json.loads(self.records[step])
            if not isinstance(row, dict) or not isinstance(row.get("failed"), list):
                raise ValueError
            if row["failed"]:
                return ("bad", "未通过", "")
            if (
                row.get("passed") is True
                and row.get("code") == 0
                and type(row.get("count")) is int
                and row["count"] > 0
                and not row.get("skipped")
                and not row.get("reason")
                and row.get("head")
                and row.get("digest")
            ):
                return ("ok", "当时通过", "")
        except (ValueError, TypeError, KeyError):
            pass
        return ("warn", "待核查", "")

    def render(self, *_):
        step = self.round.currentData()
        raw = self.records.get(step)
        if not raw:
            live = self.status == "运行中"
            self.text.setHtml(
                empty(
                    "正在执行测试" if live else "没有完整结果",
                    "请等待测试进程结束。"
                    if live
                    else "测试可能已中断，请人工核对，程序不会自动重跑。",
                )
            )
            return
        try:
            r = json.loads(raw)
            if not isinstance(r, dict) or not isinstance(r.get("failed"), list):
                raise ValueError
        except (ValueError, TypeError):
            self.text.setHtml(empty("记录无法读取", "请人工核对测试结果。"))
            return
        stale = step in self.stale
        ok = self.verdict(step)[0] == "ok"
        title = (
            "代码已变化 · 此证据已失效"
            if stale
            else "当次测试通过"
            if ok
            else "当次测试未通过"
            if r.get("failed")
            else "需要人工核查"
        )
        color = "#08785f" if ok and not stale else "#b23d32"

        def fmt(x):
            return escape(str(x if x is not None else "未记录"))

        stats = [
            ("运行用例", r.get("count")),
            ("失败或错误", len(r["failed"])),
            ("跳过或预期失败", r.get("skipped")),
            ("退出码", r.get("code")),
        ]
        metrics = "".join(
            f'<td width="25%" bgcolor="#f2f6fa"><span style="color:#53677d;font-size:9pt">{label}</span><br><span style="color:{color if i == 1 else "#18354b"};font-size:14pt"><b>{fmt(value)}</b></span></td>'
            for i, (label, value) in enumerate(stats)
        )
        lines = [
            f'<p style="font-size:13pt;color:{color}"><b>{title}</b></p>',
            '<table width="97%" cellpadding="8" cellspacing="3"><tr>'
            + metrics
            + "</tr></table>",
        ]
        if r.get("reason"):
            lines.append(f"<p>{fmt(r['reason'])}</p>")
        if r["failed"]:
            lines.append(
                "<p><b>需要检查的用例</b></p>"
                + "<br>".join(fmt(x) for x in r["failed"][:100])
            )
            if len(r["failed"]) > 100:
                lines.append("仅展示前 100 项。")
        lines.extend(
            [
                f'<p style="color:#52657a">测试时间　{fmt(r.get("stamp"))}　 · 　Python unittest</p>',
                f"<p>代码版本　{fmt(r.get('head'))}</p>"
                if self.details.isChecked()
                else "",
                f"<p>文件指纹（SHA256）　{fmt(r.get('digest'))}</p>"
                if self.details.isChecked()
                else "",
                '<p style="color:#52657a">仅证明当时的项目状态。之后改过代码，请重新验收。</p>',
            ]
        )
        self.text.setHtml("".join(lines))


class Differences(QWidget):
    def __init__(self):
        super().__init__()
        bar, self.text = section(self)
        self.round = QComboBox()
        self.scope = QComboBox()
        self.scope.addItems(["本轮变化", "累计变化"])
        self.scope.setToolTip(
            "本轮从本次实施前算起；累计从首次实施前算起。均截至所选轮实施报告返回。"
        )
        self.file = QComboBox()
        self.file.setMinimumWidth(90)
        self.file.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        bar.addWidget(self.round)
        bar.addWidget(self.scope)
        bar.addWidget(self.file, 1)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setObjectName("small")
        self.layout().insertWidget(1, self.summary)
        self.text.setAccessibleName("代码变化逐行对比")
        self.text.setLineWrapMode(QTextBrowser.NoWrap)
        self.file.setMinimumContentsLength(6)
        self.file.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.round.currentIndexChanged.connect(self.render)
        self.scope.currentIndexChanged.connect(self.render)
        self.file.currentIndexChanged.connect(self.show_file)
        self.uid = None

    def load(self, db, j):
        uid = j["uid"]
        rounds = [
            r
            for (r,) in db.execute(
                "select turn from comparisons where uid=? order by turn desc", (uid,)
            )
        ]
        if uid == self.uid and self.round.count() == len(rounds):
            return
        self.uid = uid
        self.db = db
        fill(self.round, [(f"第 {n} 轮", n) for n in rounds])
        for w in (self.scope, self.file, self.round, self.summary):
            w.setVisible(bool(rounds))
        if rounds:
            self.render()
        else:
            reason = (
                "演示没有修改真实文件。"
                if j["demo"]
                else "实施报告返回后显示。"
                if j.get("track")
                else "此任务没有开启记录。新建实际任务时可勾选「记录代码变化」。"
            )
            self.text.setHtml(empty("暂无代码记录", reason))

    def render(self, *_):
        if self.round.currentIndex() < 0:
            return
        turn = self.round.currentData()
        try:
            data = self.db.execute(
                "select data from comparisons where uid=? and turn=?", (self.uid, turn)
            ).fetchone()[0]
            result = changes.unpack(data)[self.scope.currentIndex()]
        except (zlib.error, ValueError, IndexError, TypeError):
            result = {"error": "差异记录损坏，无法读取。"}
        self.items = result.get("items", [])
        plus = sum(x["plus"] for x in self.items)
        minus = sum(x["minus"] for x in self.items)
        skipped = result.get("skipped", 0)
        self.summary.setText(
            f"已记录 {len(self.items)} 个文件　新增 {plus} 行　删除 {minus} 行　·　仅统计支持的文本"
            + (f"　另有 {skipped} 个文件未纳入" if skipped else "")
            + ("　已排除隐私规则匹配项" if result.get("private") else "")
        )
        fill(
            self.file,
            [
                (f"{x['kind']}   {x['name']}    +{x['plus']}  −{x['minus']}", i)
                for i, x in enumerate(self.items)
            ],
        )
        self.file.setVisible(bool(self.items))
        if self.items:
            self.show_file()
        else:
            self.summary.setVisible("error" not in result)
            self.text.setHtml(
                empty(
                    "无法对比" if "error" in result else "未发现可展示的变化",
                    result.get(
                        "error", "仅比较实施期间的可记录文件，不含被忽略的文件。"
                    ),
                )
            )

    def show_file(self, *_):
        if self.file.currentIndex() < 0:
            return
        x = self.items[self.file.currentIndex()]
        self.summary.show()
        self.file.setToolTip(escape(x["name"]))
        html = []
        for line in x["body"].split("\n")[:1500]:
            fg, bg = (
                ("#126349", "#e3f6ed")
                if line.startswith("+")
                else ("#a23532", "#ffebe8")
                if line.startswith("-")
                else ("#365a9b", "#eef3fd")
                if line.startswith("@@")
                else ("#40516b", "#f8fafc")
            )
            html.append(
                f'<tr><td bgcolor="{bg}"><pre style="margin:0;font-family:Consolas;color:{fg}">{escape(line) or " "}</pre></td></tr>'
            )
        self.text.setHtml(
            (
                "<p>内容超过上限，仅显示部分行。</p>"
                if x["cut"] or x["body"].count("\n") >= 1500
                else ""
            )
            + f'<p><b>{escape(x["name"])}</b>　 · 　＋ 新增　 − 删除</p><table cellspacing="0" cellpadding="3" width="100%">'
            + "".join(html)
            + "</table>"
        )
