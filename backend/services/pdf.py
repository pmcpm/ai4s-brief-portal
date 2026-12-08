from __future__ import annotations

import shutil
import subprocess
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import ROOT, settings
from ..models import BriefItem, Issue, IssueHighlight
from .categories import nonempty_category_names
from .image_caption import fallback_image_caption
from .text_format import body_paragraphs
from .contacts import editorial_contacts


TEMPLATE_PATH = ROOT / "templates" / "brief.tex"
_PDF_LOCKS: dict[int, threading.RLock] = {}
_PDF_LOCKS_GUARD = threading.Lock()


def _pdf_lock(issue_number: int) -> threading.RLock:
    with _PDF_LOCKS_GUARD:
        return _PDF_LOCKS.setdefault(issue_number, threading.RLock())


def latex_escape(value: object) -> str:
    text = "".join(
        char
        for char in str(value or "").replace("\ufffd", "")
        if char in "\n\t" or ord(char) >= 32
    )
    replacements = {
        "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
        "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}",
        "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    }
    escaped = "".join(replacements.get(char, char) for char in text)
    for number in "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳":
        escaped = escaped.replace(number, rf"\circlenumber{{{number}}}")
    # Feishu content occasionally contains unconsumed Markdown bold markers.
    return escaped.replace("**", "")


def _url(value: str) -> str:
    clean = "".join(char for char in (value or "").strip() if ord(char) >= 32).replace("**", "")
    return clean.replace("{", "%7B").replace("}", "%7D")


PDF_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def _prepare_pdf_image(attachment, image_dir: Path | None) -> Path | None:
    path = Path(attachment.local_path)
    if not path.exists() or path.suffix.lower() not in PDF_IMAGE_SUFFIXES:
        return None
    if image_dir is None:
        return path if path.suffix.lower() in {".png", ".jpg", ".jpeg"} else None
    image_dir.mkdir(parents=True, exist_ok=True)
    target = image_dir / f"attachment-{attachment.id}.png"
    try:
        with Image.open(path) as source:
            try:
                source.seek(0)
            except EOFError:
                return None
            image = ImageOps.exif_transpose(source)
            if image.mode not in {"RGB", "RGBA"}:
                image = image.convert("RGBA" if "transparency" in source.info else "RGB")
            image.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
            image.save(target, format="PNG", optimize=True)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"图片附件无法转换：{attachment.filename}（{exc}）") from exc
    return target


def _entry(item: BriefItem, image_dir: Path | None = None) -> str:
    from .source_urls import split_source_urls
    body = body_paragraphs(item.content)
    images = [a for a in item.attachments if not a.is_deleted and Path(a.local_path).is_file()
              and Path(a.local_path).suffix.lower() in PDF_IMAGE_SUFFIXES]
    inline_caption = ""
    if len(images) == 1 and not images[0].caption and body and re.match(r"^\u56fe(?:\s+|\d)", body[-1]):
        inline_caption = body.pop()
    paragraphs = "\n".join(latex_escape(part) + r"\par" for part in body)
    lines = [
        rf"\customsubsec{{{latex_escape(item.title)}}}",
        r"\begingroup\hangindent=0pt\hangafter=1\setlength{\parindent}{2em}",
        paragraphs,
        r"\endgroup",
    ]
    # The template specifies 0.6 text width; real images follow their text.
    for attachment in item.attachments:
        if attachment.is_deleted:
            continue
        path = _prepare_pdf_image(attachment, image_dir)
        if path:
            caption = attachment.caption or inline_caption or fallback_image_caption(item.title)
            caption = re.sub(r"^\u56fe(?:\s*\d+\s*|\s+)", "", caption).strip()
            lines.extend([
                r"\Needspace{0.40\textheight}",
                r"\par\vspace{1.2\baselineskip}\noindent\begin{minipage}{\linewidth}\centering",
                rf"\includegraphics[width=0.6\textwidth,height=0.32\textheight,keepaspectratio]{{\detokenize{{{path.as_posix()}}}}}",
                rf"\captionof{{figure}}{{{latex_escape(caption)}}}",
                r"\end{minipage}\par",
            ])

    metadata: list[str] = []
    if item.category_key == "policy" or (not item.category_key and item.category == "政策规划"):
        sources = split_source_urls(item.source_url or item.source_name)
        if sources:
            metadata.extend(r"信息来源：\url{" + _url(source) + "}" for source in sources)
        elif item.source_name:
            metadata.append("信息来源：" + latex_escape(item.source_name))
    elif item.source_name and not (item.category_key == "research" or (not item.category_key and item.category == "研究进展")):
        metadata.append("信息来源：" + latex_escape(item.source_name))
    if item.source_url and not (item.category_key == "policy" or (not item.category_key and item.category == "政策规划")):
        metadata.extend(r"链接：\url{" + _url(url) + "}" for url in split_source_urls(item.source_url))
    if item.patent_number:
        metadata.append("专利公开公告号：" + latex_escape(item.patent_number))
    if item.paper_venue:
        metadata.append("论文来源：" + latex_escape(item.paper_venue))
    if item.contributor:
        metadata.append("供稿人：" + latex_escape(item.contributor))
    if metadata:
        lines.extend([r"\begin{flushright}", " \\\\\n".join(metadata), r"\end{flushright}"])
    return "\n".join(lines)


def _cover(issue: Issue, highlights: list[IssueHighlight]) -> str:
    items = "\n".join(
        rf"        \item {{\heiti\bfseries\fontsize{{14pt}}{{22pt}}\selectfont {latex_escape(h.item.title)}}}"
        for h in highlights if h.item.is_active
    )
    organizations = issue.publisher_names or []
    organization_block = "\n    \\vspace{0.3cm}\n".join(
        rf"{{{{\hwzs\bfseries\fontsize{{14pt}}{{14pt}}\selectfont {latex_escape(name)} \par}}}}"
        for name in organizations
    )
    return rf"""% -------------------- 封面页 --------------------
\begin{{titlepage}}
    \centering
    \vspace*{{1.0cm}}

    % 封面主标题：华文行楷、红色、加粗
    {{\hwxk\bfseries\color{{TitleRed}}\fontsize{{32pt}}{{32pt}}\selectfont AI4Science技术动向简报 \par}}

    \vspace{{0.5cm}}

    % 期数：微软雅黑、加粗
    {{\msyh\bfseries\fontsize{{14pt}}{{14pt}}\selectfont （第 {issue.number} 期） \par}}

    \vspace{{0.3cm}}

    % 日期：中文用微软雅黑，数字由于全局设置会自动用Times New Roman
    {{\msyh\bfseries\fontsize{{14pt}}{{14pt}}\selectfont {issue.period_start:%Y 年 %m 月 %d 日} - {issue.period_end:%Y 年 %m 月 %d 日} \par}}

    \vspace{{0.1cm}}
    % 红色的稍粗横线
    {{\color{{TitleRed}}\rule{{\textwidth}}{{2.25pt}}\par}}

    \vspace{{0.3cm}}

    % “本期要目”居左，黑体加粗
    \begin{{flushleft}}
        {{\heiti\bfseries\fontsize{{14pt}}{{22pt}}\selectfont \quad 本期要目 \par}}
    \end{{flushleft}}

    \vspace{{0.1cm}}

    % 要目列表：缩进、微软雅黑、加粗
    \begin{{itemize}}[leftmargin=2cm, rightmargin=0.5cm, itemsep=0.3cm, parsep=0pt, label={{\raisebox{{-0.08ex}}{{\fontsize{{20pt}}{{20pt}}\selectfont\textbullet}}}}]
{items}
    \end{{itemize}}

    \vfill

    % 封底机构：华文中宋、加粗、居中
    {organization_block}
    \vspace*{{0.5cm}}
\end{{titlepage}}
"""


def _section(category: str, items: list[BriefItem], image_dir: Path | None = None) -> str:
    body = "\n\n".join(_entry(item, image_dir) for item in items if item.category == category)
    if not body:
        body = "本期暂无相关记录。"
    return rf"""% --- {category} ---
\newpage
\setcounter{{mysubsec}}{{0}}
\section*{{\fbox{{\heiti\LARGE\bfseries {category}}}}}
\addtocontents{{toc}}{{\protect\Needspace{{5\baselineskip}}}}
\addcontentsline{{toc}}{{section}}{{{category}}}

{body}
"""


def _back_page(issue: Issue) -> str:
    intro = latex_escape(issue.product_intro) if issue.product_intro else "《AI4Science技术动向简报》主要面向 AI for Science 领域，开展相关信息扫描、跟踪和监测。"
    statement = latex_escape(issue.product_statement) if issue.product_statement else "《AI4Science技术动向简报》所刊载文字、图片均编辑自公开信息，仅用于信息传递。"
    contacts = editorial_contacts(issue)
    width = "0.45" if len(contacts) > 1 else "0.95"
    contact_blocks = "\n\\hfill\n".join(
        rf"""\begin{{minipage}}[t]{{{width}\textwidth}}
\noindent 联系人：{latex_escape(contact.get('name', ''))}\\[0.2cm]
\noindent {latex_escape(contact.get('organization', ''))}\\[0.2cm]
\noindent 联系电话：{latex_escape(contact.get('phone', ''))}
\end{{minipage}}%""" for contact in contacts
    )
    page = r"""% -------------------- 产品声明与编辑部页 --------------------
\newpage

% 产品简介
\noindent{\fzxbs\Large 产品简介：\par}
\vspace{1ex}
{\kaishu\large
\setlength{\parindent}{2em}
__INTRO__\par
}

\vspace{1cm}

% 产品声明
\noindent{\fzxbs\Large 产品声明：\par}
\vspace{1ex}
{\kaishu\large
\setlength{\parindent}{2em}
__STATEMENT__\par
}

\vfill % 将下方的编辑部信息推至页面底端

% 红色横线
\noindent{\color{TitleRed}\rule{\textwidth}{2.25pt}\par}
\vspace{0.3cm}

% 编辑部标题
\noindent{\fzxbs\normalsize 编辑部\par}
\vspace{0.3cm}

% 双栏联系方式
{\fangsong\normalsize
\noindent
__CONTACTS__
\par}
\vspace*{1cm} % 底部留白

\end{document}
"""
    return page.replace("__INTRO__", intro).replace("__STATEMENT__", statement).replace("__CONTACTS__", contact_blocks)


def render_tex(db: Session, issue: Issue, image_dir: Path | None = None) -> str:
    if not TEMPLATE_PATH.exists():
        raise RuntimeError(f"找不到快报 LaTeX 模板：{TEMPLATE_PATH}")
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    marker = r"\begin{document}"
    if marker not in template:
        raise RuntimeError("快报 LaTeX 模板缺少 \\begin{document}")
    preamble = template.split(marker, 1)[0] + marker + "\n\n"

    items = list(db.scalars(
        select(BriefItem).options(selectinload(BriefItem.attachments))
        .where(BriefItem.issue_id == issue.id, BriefItem.is_active.is_(True), BriefItem.manual_deleted.is_(False))
        .order_by(BriefItem.submitted_at, BriefItem.id)
    ).all())
    highlights = list(db.scalars(
        select(IssueHighlight).options(selectinload(IssueHighlight.item))
        .where(IssueHighlight.issue_id == issue.id).order_by(IssueHighlight.position)
    ).all())
    highlights = [h for h in highlights if h.item.is_active and not h.item.manual_deleted]

    overview_text = issue.overview or "【测试占位】本期概述生成接口已预留。"
    overview_title = "AI4Science技术动向概述" if issue.number >= 26 else "科学基础大模型技术动向概述"
    overview = "\n\n".join(latex_escape(part.strip()) + r"\par" for part in overview_text.splitlines() if part.strip())
    contents = r"""% -------------------- 目录页 --------------------
\newpage
\pagestyle{empty} % 目录页不标出页码，去除所有页眉页脚
\tableofcontents
\newpage

% -------------------- 正文部分 --------------------
\pagestyle{main} % 启用包含中间页码的页脚格式，同时去除左上角的"目录"两字
\pagenumbering{arabic}
\setcounter{page}{1} % 页码从这一页开始从1起

\fangsong % 正文的中文字体用仿宋

% --- 概述 ---
\setcounter{mysubsec}{0}
% 将字号调整为 \large，与下文的小标题完全一致
\section*{\makebox[\linewidth]{\hwzs\large\bfseries 科学基础大模型技术动向概述}}
\addcontentsline{toc}{section}{科学基础大模型技术动向概述}
\setlength{\parindent}{2em}
""".replace("科学基础大模型技术动向概述", overview_title) + overview + "\n\n"

    categories = nonempty_category_names(db, issue, items)
    return (preamble + _cover(issue, highlights) + contents
            + "\n".join(_section(category, items, image_dir) for category in categories)
            + "\n" + _back_page(issue))


def generate_pdf(db: Session, issue: Issue) -> Path:
    # Windows cannot delete/overwrite an aux file while another XeLaTeX process
    # is using it. Serialize generation per issue and replace the public PDF
    # atomically only after the complete compilation succeeds.
    with _pdf_lock(issue.number):
        settings.ensure_dirs()
        executable = shutil.which(settings.xelatex_path) or settings.xelatex_path
        work = settings.pdf_work_dir / f"issue-{issue.number}"
        work.mkdir(parents=True, exist_ok=True)
        tex = work / f"issue-{issue.number}.tex"
        for suffix in (".aux", ".toc", ".out", ".log"):
            artifact = work / f"issue-{issue.number}{suffix}"
            if artifact.exists():
                artifact.unlink()
        tex.write_text(render_tex(db, issue, work / "images"), encoding="utf-8")
        command = [str(executable), "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", tex.name]
        for _ in range(2):
            result = subprocess.run(command, cwd=work, capture_output=True, text=True,
                                    timeout=600, encoding="utf-8", errors="replace")
            if result.returncode:
                output = (result.stdout + "\n" + result.stderr)[-6000:]
                raise RuntimeError("XeLaTeX 编译失败：\n" + output)

        target = settings.pdf_dir / f"AI4Science技术动向简报-第{issue.number}期.pdf"
        temporary_target = target.with_name(target.name + f".tmp-{os.getpid()}-{threading.get_ident()}")
        shutil.copy2(work / f"issue-{issue.number}.pdf", temporary_target)
        os.replace(temporary_target, target)
        issue.pdf_path = str(target)
        issue.pdf_version += 1
        issue.pdf_error = ""
        issue.updated_at = datetime.utcnow()
        db.flush()
        return target
