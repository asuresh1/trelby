import codecs
import io
import re
import zipfile
from typing import List, Optional

import wx
from lxml import etree

import trelby.config as config
import trelby.gutil as gutil
import trelby.misc as misc
import trelby.screenplay as screenplay
import trelby.titles as titles
import trelby.util as util
from trelby.importdlg import ImportDlg
from trelby.indent import Indent
from trelby.line import Line

# special linetype that means that indent contains action and scene lines,
# and scene lines are the ones that begin with "EXT." or "INT."
SCENE_ACTION = -2

# special linetype that means don't import those lines; useful for page
# numbers etc
IGNORE = -3

# special linetype that means that indentation doesn't tell the element
# type, so it's detected separately for each line from its content
AUTO = -4

SCENE_RE = re.compile(r"^(INT\.?/EXT|EXT\.?/INT|I/E|INT|EXT|EST)[ .]", re.IGNORECASE)

# scene heading with scene numbers on one or both sides, as found in
# shooting scripts
NUMBERED_SCENE_RE = re.compile(
    r"^(?:[A-Z]?\d+[A-Z]?\.?\s+)?"
    r"((?:INT\.?/EXT|EXT\.?/INT|I/E|INT|EXT|EST)[ .].*?)"
    r"(?:\s{2,}[A-Z]?\d+[A-Z]?\.?)?$"
)

TRANSITION_RE = re.compile(
    r"^([A-Z ]+ TO:|(SMASH |MATCH |JUMP )?CUT TO BLACK[.:]?|"
    r"FADE (IN|OUT)[.:]?|FADE TO BLACK[.:]?|DISSOLVE[.:])$"
)

# page break markers left over from paginated sources
PAGE_MARKER_RE = re.compile(
    r"^(\(MORE\)|\(CONTINUED\)|([A-Z]?\d+\s+)?CONTINUED:(\s*\(\d+\))?(\s+[A-Z]?\d+)?)$"
)

# page numbers. only to be removed when they stand alone, since a line of
# dialogue or action can also consist of just a number.
PAGE_NUMBER_RE = re.compile(r"^\d{1,3}[A-Z]?\.$")


# load a plain text file, which may use some other encoding than UTF-8.
# returns None on errors.
def loadText(fileName, frame):
    data = util.loadFile(fileName, frame, -1, True)

    if data == None:
        return None

    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("UTF-16", "replace")
    else:
        try:
            text = data.decode("UTF-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", "replace")

    return util.fixNL(text).replace("\xa0", " ")


# True if s (stripped) looks like a character name above dialogue.
def looksLikeCue(s):
    if SCENE_RE.match(s) or TRANSITION_RE.match(s) or s.startswith("("):
        return False

    # remove extensions like (V.O.) or (cont'd)
    name = re.sub(r"\s*\([^()]*\)", "", s).strip()

    if not name or len(name) > 40 or len(name.split()) > 5:
        return False

    # allow names like McCLANE
    if not re.sub(r"\bMa?c(?=[A-Z])", "MC", name).isupper():
        return False

    if name[-1] in "!?,:;-":
        return False

    # a final period is only fine in abbreviations like JR.
    return not (name[-1] == "." and len(name.split()[-1]) > 4)


# like importTextFile, but for Adobe Story files.
def importAstx(fileName, frame):
    # astx files are xml files. The textlines can be found under
    # AdobeStory/document/stream/section/scene/paragraph which contain
    # one or more textRun/break elements, to be joined. The paragraph
    # attribute "element" gives us the element style.

    data = util.loadFile(fileName, frame, -1)

    if data == None:
        return None

    if len(data) == 0:
        wx.MessageBox(_("File is empty."), _("Error"), wx.OK, frame)

        return None

    elemMap = {
        "Action": screenplay.ACTION,
        "Character": screenplay.CHARACTER,
        "Dialog": screenplay.DIALOGUE,
        "Parenthetical": screenplay.PAREN,
        "SceneHeading": screenplay.SCENE,
        "Shot": screenplay.SHOT,
        "Transition": screenplay.TRANSITION,
    }

    try:
        root = etree.XML(data)
    except etree.XMLSyntaxError as e:
        wx.MessageBox(_("Error parsing file: {}".format(e)), _("Error"), wx.OK, frame)
        return None

    lines = []

    def addElem(eleType, items):
        # if elem ends in a newline, last line is empty and useless;
        # get rid of it
        if not items[-1] and (len(items) > 1):
            items = items[:-1]

        for s in items[:-1]:
            lines.append(Line(screenplay.LB_FORCED, eleType, util.cleanInput(s)))

        lines.append(Line(screenplay.LB_LAST, eleType, util.cleanInput(items[-1])))

    for para in root.xpath("/AdobeStory/document/stream/section/scene/paragraph"):
        lt = elemMap.get(para.get("element"), screenplay.ACTION)

        items = []
        s = ""

        for text in para:
            if text.tag == "textRun" and text.text:
                s += text.text
            elif text.tag == "break":
                items.append(s.rstrip())
                s = ""

        items.append(s.rstrip())

        addElem(lt, items)

    if not lines:
        wx.MessageBox(_("File has no content."), _("Error"), wx.OK, frame)
        return None

    return lines


# like importTextFile, but for fadein files.
def importFadein(fileName, frame):
    # Fadein file is a zipped document.xml file.
    # the .xml is in open screenplay format:
    # http://sourceforge.net/projects/openscrfmt/files/latest/download

    try:
        with zipfile.ZipFile(fileName) as fadein_file:
            with fadein_file.open("document.xml") as fadein_document:
                data = fadein_document.read()
    except:
        wx.MessageBox(_("File is not a valid .fadein file."), _("Error"), wx.OK, frame)
        return None

    if data == None:
        return None

    if len(data) == 0:
        wx.MessageBox(_("File is empty."), _("Error"), wx.OK, frame)
        return None

    elemMap = {
        "Action": screenplay.ACTION,
        "Character": screenplay.CHARACTER,
        "Dialogue": screenplay.DIALOGUE,
        "Parenthetical": screenplay.PAREN,
        "Scene Heading": screenplay.SCENE,
        "Shot": screenplay.SHOT,
        "Transition": screenplay.TRANSITION,
    }

    try:
        root = etree.XML(data)
    except etree.XMLSyntaxError as e:
        wx.MessageBox(_("Error parsing file: {}".format(e)), _("Error"), wx.OK, frame)
        return None

    lines = []

    def addElem(eleType, lns):
        # if elem ends in a newline, last line is empty and useless;
        # get rid of it
        if not lns[-1] and (len(lns) > 1):
            lns = lns[:-1]

        for s in lns[:-1]:
            lines.append(Line(screenplay.LB_FORCED, eleType, util.cleanInput(s)))

        lines.append(Line(screenplay.LB_LAST, eleType, util.cleanInput(lns[-1])))

    # removes html formatting from s, and returns list of lines.
    # if s is None, return a list with single empty string.
    re_rem = [r"<font[^>]*>", r"<size[^>]*>", r"<bgcolor[^>]*>"]
    rem = [
        "<b>",
        "</b>",
        "<i>",
        "</i>",
        "<u>",
        "</u>",
        "</font>",
        "</size>",
        "</bgcolor>",
    ]

    def sanitizeStr(s):
        if s:
            s = "" + s
            for r in re_rem:
                s = re.sub(r, "", s)
            for r in rem:
                s = s.replace(r, "")

            if s:
                return s.split("<br>")
            else:
                return [""]
        else:
            return [""]

    for para in root.xpath("paragraphs/para"):
        # check for notes/synopsis, import as Note.
        if para.get("note"):
            lt = screenplay.NOTE
            items = sanitizeStr("" + para.get("note"))
            addElem(lt, items)

        if para.get("synopsis"):
            lt = screenplay.NOTE
            items = sanitizeStr("" + para.get("synopsis"))
            addElem(lt, items)

        # look for the <style> and <text> tags. Bail if no <text> found.
        styl = para.xpath("style")
        txt = para.xpath("text")
        if txt:
            if styl:
                lt = elemMap.get(styl[0].get("basestylename"), screenplay.ACTION)
            else:
                lt = screenplay.ACTION

            items = sanitizeStr(txt[0].text)

            if (lt == screenplay.PAREN) and items and (items[0][0] != "("):
                items[0] = "(" + items[0]
                items[-1] = items[-1] + ")"
        else:
            continue

        addElem(lt, items)

    if len(lines) == 0:
        wx.MessageBox(
            _("The file contains no importable lines"), _("Error"), wx.OK, frame
        )
        return None

    return lines


# like importTextFile, but for Celtx files.
def importCeltx(fileName, frame):
    # Celtx files are zipfiles, and the script content is within a file
    # called "script-xxx.html", where xxx can be random.
    try:
        z = zipfile.ZipFile(fileName)
    except:
        wx.MessageBox(
            _("File is not a valid Celtx script file."), _("Error"), wx.OK, frame
        )
        return None

    files = z.namelist()
    scripts = [s for s in files if s.startswith("script")]

    if len(scripts) == 0:
        wx.MessageBox(
            _("Unable to find script in this Celtx file."), _("Error"), wx.OK, frame
        )
        return None

    f = z.open(scripts[0])
    content = f.read()
    z.close()

    if not content:
        wx.MessageBox(_("Script seems to be empty."), _("Error"), wx.OK, frame)
        return None

    elemMap = {
        "action": screenplay.ACTION,
        "character": screenplay.CHARACTER,
        "dialog": screenplay.DIALOGUE,
        "parenthetical": screenplay.PAREN,
        "sceneheading": screenplay.SCENE,
        "shot": screenplay.SHOT,
        "transition": screenplay.TRANSITION,
        "act": screenplay.ACTBREAK,
    }

    try:
        parser = etree.HTMLParser()
        root = etree.XML(content, parser)
    except etree.XMLSyntaxError as e:
        wx.MessageBox(_("Error parsing file: {}".format(e)), _("Error"), wx.OK, frame)
        return None

    lines = []

    def addElem(eleType, lns):
        # if elem ends in a newline, last line is empty and useless;
        # get rid of it
        if not lns[-1] and (len(lns) > 1):
            lns = lns[:-1]

        for s in lns[:-1]:
            lines.append(Line(screenplay.LB_FORCED, eleType, util.cleanInput(s)))

        lines.append(Line(screenplay.LB_LAST, eleType, util.cleanInput(lns[-1])))

    for para in root.xpath("/html/body/p"):
        items = []
        for line in para.itertext():
            text = line.replace("\n", " ").strip()
            if text != "":
                items.append(text)

        lt = elemMap.get(para.get("class"), screenplay.ACTION)

        if items:
            addElem(lt, items)

    if len(lines) == 0:
        wx.MessageBox(
            _("The file contains no importable lines"), _("Error"), wx.OK, frame
        )
        return None

    return lines


# like importTextFile, but for Final Draft files.
def importFDX(fileName, frame):
    elemMap = {
        "Action": screenplay.ACTION,
        "Character": screenplay.CHARACTER,
        "Dialogue": screenplay.DIALOGUE,
        "Parenthetical": screenplay.PAREN,
        "Scene Heading": screenplay.SCENE,
        "Shot": screenplay.SHOT,
        "Transition": screenplay.TRANSITION,
    }

    data = util.loadFile(fileName, frame, -1)

    if data == None:
        return None

    if len(data) == 0:
        wx.MessageBox(_("File is empty."), _("Error"), wx.OK, frame)

        return None

    # https://github.com/trelby/trelby/issues/61
    data = data.replace("\u2028", "\n")

    try:
        root = etree.XML(data.encode("UTF-8"))
        lines = []

        def addElem(eleType, eleText):
            lns = eleText.split("\n")

            # if elem ends in a newline, last line is empty and useless;
            # get rid of it
            if not lns[-1] and (len(lns) > 1):
                lns = lns[:-1]

            for s in lns[:-1]:
                lines.append(Line(screenplay.LB_FORCED, eleType, util.cleanInput(s)))

            lines.append(Line(screenplay.LB_LAST, eleType, util.cleanInput(lns[-1])))

        for para in root.xpath("Content//Paragraph"):
            addedNote = False
            et = para.get("Type")

            # Check for script notes
            s = ""
            for notes in para.xpath("ScriptNote/Paragraph/Text"):
                if notes.text:
                    s += notes.text

                # FD has AdornmentStyle set to "0" on notes with newline.
                if notes.get("AdornmentStyle") == "0":
                    s += "\n"

            if s:
                addElem(screenplay.NOTE, s)
                addedNote = True

            # "General" has embedded Dual Dialogue paragraphs inside it;
            # nothing to do for the General element itself.
            #
            # If no type is defined (like inside scriptnote), skip.
            if (et == "General") or (et is None):
                continue

            s = ""
            for text in para.xpath("Text"):
                # text.text is None for paragraphs with no text, and +=
                # blows up trying to add a string object and None, so
                # guard against that
                if text.text:
                    s += text.text

            # don't remove paragraphs with no text, unless that paragraph
            # contained a scriptnote
            if s or not addedNote:
                lt = elemMap.get(et, screenplay.ACTION)
                addElem(lt, s)

        if len(lines) == 0:
            wx.MessageBox(
                _("The file contains no importable lines"), _("Error"), wx.OK, frame
            )
            return None

        return lines

    except etree.XMLSyntaxError as e:
        wx.MessageBox(_("Error parsing file: {}".format(e)), _("Error"), wx.OK, frame)
        return None


# import Fountain files.
# http://fountain.io
def importFountain(fileName, frame, titlePages):
    # regular expressions for fountain markdown.
    # https://github.com/vilcans/screenplain/blob/master/screenplain/richstring.py
    ire = re.compile(
        # one star
        r"\*"
        # anything but a space, then text
        r"([^\s].*?)"
        # finishing with one star
        r"\*"
        # must not be followed by star
        r"(?!\*)"
    )
    bre = re.compile(
        # two stars
        r"\*\*"
        # must not be followed by space
        r"(?=\S)"
        # inside text
        r"(.+?[*_]*)"
        # finishing with two stars
        r"(?<=\S)\*\*"
    )
    ure = re.compile(
        # underline
        r"_"
        # must not be followed by space
        r"(?=\S)"
        # inside text
        r"([^_]+)"
        # finishing with underline
        r"(?<=\S)_"
    )
    boneyard_re = re.compile("/\\*.*?\\*/", flags=re.DOTALL)

    # random magicstring used to escape literal star '\*'
    literalstar = "Aq7RR"

    # returns s with markdown formatting removed.
    def unmarkdown(s):
        s = s.replace("\\*", literalstar)
        for style in (bre, ire, ure):
            s = style.sub(r"\1", s)
        return s.replace(literalstar, "*")

    data = loadText(fileName, frame)

    if data == None:
        return None, titlePages

    if len(data) == 0:
        wx.MessageBox(_("File is empty."), _("Error"), wx.OK, frame)
        return None, titlePages

    inf = []
    inf.append(misc.CheckBoxItem(_("Import titles to title page.")))
    inf.append(misc.CheckBoxItem(_("Import titles as action lines."), selected=False))
    inf.append(misc.CheckBoxItem(_("Remove unsupported formatting markup.")))
    inf.append(misc.CheckBoxItem(_("Import section/synopsis as notes.")))

    dlg = misc.CheckBoxDlg(
        frame, _("Fountain import options"), inf, _("Import options:"), False
    )

    if dlg.ShowModal() != wx.ID_OK:
        dlg.Destroy()
        return None, titlePages

    importTitlePage = inf[0].selected
    importTitles = inf[1].selected
    removeMarkdown = inf[2].selected
    importSectSyn = inf[3].selected

    # pre-process data - remove boneyard.
    data = boneyard_re.sub("", data)
    prelines = data.split("\n")

    tabWidth = 4
    lns = []
    TWOSPACE = "  "
    skipone = False

    # First check if title lines are present. They're the first block of
    # lines, and the first one has to start with a known title page key.
    c = 0
    while c < len(prelines) and prelines[c].strip() != "":
        c += 1

    titleKeys = re.compile(
        r"^(title|credit|authors?|source|notes|draft date|date|contact|"
        r"copyright|revision)\s*:",
        re.IGNORECASE,
    )
    titleLines = []

    if c > 0 and titleKeys.match(prelines[0]):
        titleLines = prelines[:c]
        prelines = prelines[c + 1 :]

    if titleLines and importTitlePage:
        # list of [key, values]
        gatheredTitles = []

        for l in titleLines:
            match = re.match(r"^([^\s:][^:]*):(.*)$", l)
            if match:
                value = match.group(2).strip("_* \t")
                gatheredTitles.append(
                    [match.group(1).strip() + ":", [value] if value else []]
                )
            else:
                gatheredTitles[-1][1].append(l.strip("_* \t"))

        if not titlePages:
            titlePages.append([])

        # replace default titles with imported ones
        leftX = 15.0
        leftY = 220.0
        centreX = 0.0
        centreY = 150.0
        for key, items in gatheredTitles:
            if not items:
                continue

            lkey = key.lower()
            titlenr = {
                "title:": 0,
                "author:": 1,
                "authors:": 1,
                "contact:": 2,
            }.get(lkey)

            if titlenr == 1:
                items = ["by", ""] + items

            if titlenr is not None and titlenr < len(titlePages[0]):
                titlePages[0][titlenr].items = items
                continue

            if lkey in ("credit:", "source:"):
                centred = True
                thisX = centreX
                thisY = centreY
                centreY += 5
            else:
                centred = False
                thisX = leftX
                thisY = leftY
                leftY -= 5

            if len(items) == 1:
                newItems = [key + " " + items[0]]
            else:
                newItems = [key] + items

            titlePages[0].append(
                titles.TitleString(newItems, y=thisY, isCentered=centred)
            )

    if titleLines and importTitles:
        for l in titleLines:
            lns.append(
                Line(
                    screenplay.LB_FORCED,
                    screenplay.ACTION,
                    util.toInputStr(l.expandtabs(tabWidth)),
                )
            )
        lns.append(Line(screenplay.LB_FORCED, screenplay.ACTION, ""))

    # multi-line notes are joined into one line
    joined = []
    i = 0
    while i < len(prelines):
        l = prelines[i]
        if l.lstrip().startswith("[[") and "]]" not in l:
            end = i + 1
            while end < len(prelines) and "]]" not in prelines[end]:
                end += 1
            if end < len(prelines):
                l = " ".join(x.strip() for x in prelines[i : end + 1] if x.strip())
                i = end
        joined.append(l)
        i += 1

    lines = []

    for l in joined:
        if l != TWOSPACE:
            lines.append(util.toInputStr(l.expandtabs(tabWidth)))
        else:
            lines.append(TWOSPACE)

    linesLen = len(lines)

    speechTypes = (screenplay.CHARACTER, screenplay.PAREN, screenplay.DIALOGUE)

    def isPrevEmpty():
        if not lns:
            return True
        return lns[-1].text == "" or lns[-1].lt == screenplay.NOTE

    def isInSpeech():
        # notes may appear in the middle of dialogue, so look past them
        for ln in reversed(lns):
            if ln.lt != screenplay.NOTE:
                return ln.text != "" and ln.lt in speechTypes
        return False

    # looks ahead to check if next line is empty
    def isNextEmpty(i):
        return i + 1 >= len(lines) or lines[i + 1].strip() == ""

    def isParenOpen():
        if not lns or lns[-1].lt != screenplay.PAREN:
            return False
        return not lns[-1].text.endswith(")")

    def isScene(s):
        if s.endswith(TWOSPACE):
            return False
        if s.startswith(".") and not s.startswith(".."):
            return True
        return bool(SCENE_RE.match(s))

    def isTransition(s):
        return (s.isupper() and s.endswith("TO:")) or (
            s.startswith(">") and not s.endswith("<")
        )

    def isCentered(s):
        return s.startswith(">") and s.endswith("<")

    def isPageBreak(s):
        return s.startswith("===") and s.lstrip("=") == ""

    def isCharacter(s):
        if s.startswith("@"):
            return True
        # extensions like (on radio) may be in lower case
        return s.split("(")[0].isupper() and not s.startswith(">")

    def isNote(s):
        return s.startswith("[[") and s.endswith("]]")

    def isSection(s):
        return s.startswith("#")

    def isSynopsis(s):
        return s.startswith("=") and not s.startswith("==")

    # first pass - identify linetypes
    for i in range(linesLen):
        if skipone:
            skipone = False
            continue

        s = lines[i]
        sl = s.strip()
        # mark as ACTION by default.
        line = Line(screenplay.LB_FORCED, screenplay.ACTION, s)

        # Start testing lines for element type. The order matters.
        if sl == "":
            # two spaces keep an empty line inside dialogue. any other
            # whitespace-only line is just an empty line.
            if s == TWOSPACE and isInSpeech():
                line.lt = screenplay.DIALOGUE
                line.text = TWOSPACE
            else:
                line.text = ""

        elif isNote(sl):
            line.lt = screenplay.NOTE
            line.text = sl[2:-2].strip()

        elif isSection(sl) or isSynopsis(sl):
            if not importSectSyn:
                if isNextEmpty(i):
                    skipone = True
                continue

            line.lt = screenplay.NOTE
            line.text = sl.lstrip("=#").strip()

        elif isCentered(sl):
            # we don't support center align, so simply add required indent.
            tmp = sl[1:-1].strip()
            width = frame.panel.ctrl.sp.cfg.getType(screenplay.ACTION).width
            if len(tmp) < width:
                tmp = " " * ((width - len(tmp)) // 2) + tmp
            line.text = tmp

        elif isPageBreak(sl):
            # do nothing - import as action.
            line.text = sl

        elif isInSpeech():
            if sl.startswith("(") or isParenOpen():
                line.lt = screenplay.PAREN
            else:
                line.lt = screenplay.DIALOGUE
                if sl.startswith("~"):
                    sl = sl[1:]
            line.text = sl

        elif sl.startswith("!"):
            line.text = s.replace("!", "", 1).rstrip()

        elif isScene(sl) and (isPrevEmpty() or sl.isupper() or sl.startswith(".")):
            line.lt = screenplay.SCENE
            if sl.startswith("."):
                sl = sl[1:]
            # remove scene numbers, e.g. #12A#
            line.text = re.sub(r"\s*#[\w.-]+#$", "", sl)

        elif isTransition(sl) and isPrevEmpty() and isNextEmpty(i):
            line.lt = screenplay.TRANSITION
            if sl.startswith(">"):
                sl = sl[1:].lstrip()
            line.text = sl

        elif (
            isCharacter(sl)
            and isPrevEmpty()
            and not isNextEmpty(i)
            and not s.endswith(TWOSPACE)
        ):
            line.lt = screenplay.CHARACTER
            line.text = sl[1:] if sl.startswith("@") else sl

        else:
            line.text = s.rstrip()

        if removeMarkdown:
            line.text = unmarkdown(line.text)
            if line.lt == screenplay.CHARACTER and line.text.endswith("^"):
                line.text = line.text[:-1].rstrip()

        lns.append(line)

    ret = []

    # second pass helper functions.
    def isLastLBForced():
        return ret and ret[-1].lb == screenplay.LB_FORCED

    def makeLastLBLast():
        if ret:
            ret[-1].lb = screenplay.LB_LAST

    def isRetPrevType(t):
        return ret and ret[-1].lt == t

    # second pass - remove unneeded empty lines, and fix the linebreaks.
    for ln in lns:
        if ln.text == "":
            if isLastLBForced():
                makeLastLBLast()
            else:
                ret.append(ln)

        elif not isRetPrevType(ln.lt):
            makeLastLBLast()
            ret.append(ln)

        else:
            ret.append(ln)

    makeLastLBLast()
    return ret, titlePages


# import text file from fileName, return list of Line objects for the
# screenplay or None if something went wrong. returned list always
# contains at least one line.
def importTextFile(fileName: str, frame: wx.Frame) -> Optional[List[Line]]:

    data = loadText(fileName, frame)

    if data == None:
        return None

    if len(data) == 0:
        wx.MessageBox(_("File is empty."), _("Error"), wx.OK, frame)

        return None

    # some scripts saved from web pages still contain formatting tags
    data = re.sub(r"</?(b|i|u|pre|html|body)>", "", data, flags=re.IGNORECASE)

    # form feeds separate pages in text extracted from PDF files
    lines = data.replace("\f", "\n").split("\n")

    tabWidth = 4

    # True if there's no script text on line i
    def isEmpty(i):
        if i < 0 or i >= len(lines):
            return True

        s = lines[i].strip()

        return not s or bool(PAGE_MARKER_RE.match(s))

    pageNumbers = {
        i
        for i in range(len(lines))
        if PAGE_NUMBER_RE.match(lines[i].strip()) and isEmpty(i - 1) and isEmpty(i + 1)
    }

    for i in range(len(lines)):
        s = util.toInputStr(lines[i].rstrip().expandtabs(tabWidth))

        if s.strip() == "" or i in pageNumbers or PAGE_MARKER_RE.match(s.strip()):
            s = ""
        else:
            # remove scene numbers, keeping the indentation
            m = NUMBERED_SCENE_RE.match(s.strip())
            if m and m.group(1) != s.strip():
                s = " " * util.countInitial(s, " ") + m.group(1)

        lines[i] = s

    indDict = analyzeIndents(lines)

    if len(indDict) == 0:
        wx.MessageBox(_("File contains only empty lines."), _("Error"), wx.OK, frame)

        return None

    dlg = ImportDlg(frame, list(indDict.values()), SCENE_ACTION, IGNORE, AUTO)

    if dlg.ShowModal() != wx.ID_OK:
        dlg.Destroy()

        return None

    dlg.Destroy()

    # without empty lines, we have to guess where dialogue ends
    hasEmptyLines = sum(not s for s in lines) * 10 > len(lines)

    ret = []

    # state used for lines whose type is detected from content
    inSpeech = False
    inParen = False

    for i in range(len(lines)):
        s = lines[i]
        cnt = util.countInitial(s, " ")
        s = s.strip()

        if not s:
            if ret:
                ret[-1].lb = screenplay.LB_LAST

            inSpeech = inParen = False

            continue

        lt = indDict[cnt].lt

        if lt == IGNORE:
            continue

        if lt == AUTO:
            nextLine = lines[i + 1].strip() if i + 1 < len(lines) else ""

            if SCENE_RE.match(s) and (not inSpeech or s.isupper()):
                lt = screenplay.SCENE
            elif TRANSITION_RE.match(s):
                lt = screenplay.TRANSITION
            elif (
                looksLikeCue(s)
                and nextLine
                and not SCENE_RE.match(nextLine)
                and (not inSpeech or not hasEmptyLines)
            ):
                lt = screenplay.CHARACTER
            elif inSpeech and (inParen or s.startswith("(")):
                lt = screenplay.PAREN
            elif inSpeech and not (
                not hasEmptyLines
                and len(s) > 45
                and ret
                and ret[-1].lt == screenplay.DIALOGUE
                and ret[-1].text.endswith((".", "!", "?"))
            ):
                lt = screenplay.DIALOGUE
            else:
                lt = screenplay.ACTION

        elif lt == SCENE_ACTION:
            if SCENE_RE.match(s) and s.split()[0].isupper():
                lt = screenplay.SCENE
            elif TRANSITION_RE.match(s):
                lt = screenplay.TRANSITION
            else:
                lt = screenplay.ACTION

        inSpeech = lt in (screenplay.CHARACTER, screenplay.PAREN, screenplay.DIALOGUE)
        inParen = lt == screenplay.PAREN and not s.endswith(")")

        if ret:
            prev = ret[-1]

            # these never continue from the previous line
            if (
                (prev.lt != lt)
                or lt in (screenplay.SCENE, screenplay.CHARACTER, screenplay.TRANSITION)
                or (lt == screenplay.PAREN and prev.text.endswith(")"))
            ):
                prev.lb = screenplay.LB_LAST

        if lt == screenplay.CHARACTER:
            if s.upper().endswith("(CONT'D)"):
                s = s.upper()[:-8].rstrip()

        elif lt == screenplay.PAREN:
            if s == "(continuing)":
                s = ""

        if s:
            ret.append(screenplay.Line(screenplay.LB_SPACE, lt, s))

    if len(ret) == 0:
        ret.append(screenplay.Line(screenplay.LB_LAST, screenplay.ACTION))

    # make sure the last line ends an element
    ret[-1].lb = screenplay.LB_LAST

    return ret


# group the lines of a text file by their indentation, and guess the line
# type of each group from what the lines in it look like. returns a dict
# with indent level as the key and Indent as the value.
def analyzeIndents(lines):
    indDict = {}

    # is the previous line a part of a speech (character name or what
    # follows it without an empty line in between)
    inSpeech = False
    inParen = False

    for i, s in enumerate(lines):
        if not s:
            inSpeech = inParen = False

            continue

        cnt = util.countInitial(s, " ")
        text = s.strip()

        ind = indDict.get(cnt)
        if not ind:
            ind = Indent(cnt)
            indDict[cnt] = ind

        ind.lines.append(text)

        nextLine = lines[i + 1] if i + 1 < len(lines) else ""
        isCue = bool(
            looksLikeCue(text) and nextLine and not SCENE_RE.match(nextLine.strip())
        )

        if isCue:
            ind.cue += 1

            if util.countInitial(nextLine, " ") == cnt:
                ind.flatCue += 1

        if SCENE_RE.match(text):
            ind.sceneStart += 1

        if TRANSITION_RE.match(text):
            ind.trans += 1

        isParen = inSpeech and (inParen or text.startswith("("))

        if isParen:
            ind.paren += 1
        elif inSpeech and not isCue:
            ind.speech += 1

        inParen = isParen and not text.endswith(")")
        inSpeech = isCue or (inSpeech and not SCENE_RE.match(text))

    for v in indDict.values():
        n = len(v.lines)

        # character names and their dialogue share this indent
        if v.flatCue and (v.flatCue * 8 >= n):
            v.lt = AUTO
        elif v.cue * 2 > n:
            v.lt = screenplay.CHARACTER
        elif v.paren * 2 > n:
            v.lt = screenplay.PAREN
        elif v.trans * 2 > n:
            v.lt = screenplay.TRANSITION
        elif v.speech * 2 > n:
            v.lt = screenplay.DIALOGUE
        elif v.sceneStart:
            v.lt = SCENE_ACTION
        else:
            v.lt = screenplay.ACTION

    return indDict
