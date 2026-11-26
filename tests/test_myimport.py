import os
import sys
from typing import Union
from unittest import mock

import tests.u as u
import trelby.screenplay as screenplay
from trelby.line import Line

wxMock = mock.Mock()
wxMock.ID_OK = 1
wxMock.Dialog.ShowModal.return_value = wxMock.ID_OK

sys.modules["wx"] = wxMock

import trelby.myimport as myimport


def testImportCeltx() -> None:
    u.init()
    location = os.path.dirname(__file__)
    pathToTestScriptCeltx = os.path.join(location, "fixtures/test.celtx")

    importedLines = myimport.importCeltx(pathToTestScriptCeltx, mock.Mock())

    assert importedLines is not None

    # in order to compare the screenplays, we need to reformat it with the same configuration as the loaded one
    importedScreenplay = u.new()
    importedScreenplay.lines = importedLines
    importedScreenplay.reformatAll()

    expectedScreenplay = u.load()

    for line, expectedLine in zip(importedScreenplay.lines, expectedScreenplay.lines):
        assert line == expectedLine


def testImportTextFile() -> None:
    u.init()
    location = os.path.dirname(__file__)
    pathToTestScriptTxt = os.path.join(location, "fixtures/test.txt")

    lines = myimport.importTextFile(pathToTestScriptTxt, mock.Mock())

    expectedScreenplay = u.load()
    for line, expectedLine in zip(lines, expectedScreenplay.lines):
        assert TextImportMatcher(line) == TextImportMatcher(expectedLine)


class TextImportMatcher:
    line: Line

    def __init__(self, line: Line):
        self.line = line

    def __eq__(self, other):
        """
        The text import has some known limitations:
            - depending on the export config, some lines are all caps, so it can't reliably preserve case
            - it can't reliably detect linebreak types
            - sometimes, it can't distinguish ACTION from SCENE types
        That's why this implementation is not so hard on it, and only compares the text case-insensitively, doesn't
        compare linebreak types at all and only compares the line type if it's not ACTION or SCENE
        """
        if not isinstance(other, TextImportMatcher):
            return NotImplemented
        if self.line.text.lower() != other.line.text.lower():
            return False
        if (
            self.line.lt != screenplay.ACTION
            and self.line.lt != screenplay.SCENE
            and self.line.lt != other.line.lt
        ):
            return False
        return True

    def __repr__(self) -> str:
        return self.line.__str__()


def importText(tmp_path, text: str, encoding: str = "UTF-8") -> list:
    u.init()
    path = tmp_path / "script.txt"
    path.write_bytes(text.encode(encoding))

    # accept the suggested styles in the "Adjust styles" dialog
    with mock.patch.object(myimport, "ImportDlg") as dlg:
        dlg.return_value.ShowModal.return_value = myimport.wx.ID_OK
        lines = myimport.importTextFile(str(path), mock.Mock())

    return [(line.lt, line.text) for line in lines]


def testImportTextActionWithOwnIndentIsNotCharacter(tmp_path) -> None:
    text = """\
1     INT. KITCHEN - DAY                                       1

          Mara fills the kettle and stares out of the window
          at the empty yard.

          The phone rings. She ignores it.

                              MARA
                    Not today.

                                                            2.

          It rings again.
"""
    assert importText(tmp_path, text) == [
        (screenplay.SCENE, "INT. KITCHEN - DAY"),
        (screenplay.ACTION, "Mara fills the kettle and stares out of the window"),
        (screenplay.ACTION, "at the empty yard."),
        (screenplay.ACTION, "The phone rings. She ignores it."),
        (screenplay.CHARACTER, "MARA"),
        (screenplay.DIALOGUE, "Not today."),
        (screenplay.ACTION, "It rings again."),
    ]


def testImportTextWithoutIndentation(tmp_path) -> None:
    text = "INT. CAFÉ - DAY\n\nMara waits.\n\nMARA\n(quietly)\nNot today.\n"

    assert importText(tmp_path, text, "cp1252") == [
        (screenplay.SCENE, "INT. CAFÉ - DAY"),
        (screenplay.ACTION, "Mara waits."),
        (screenplay.CHARACTER, "MARA"),
        (screenplay.PAREN, "(quietly)"),
        (screenplay.DIALOGUE, "Not today."),
    ]


def testImportTextKeepsNumberInDialogue(tmp_path) -> None:
    text = """\
2.

INT. LAB - DAY

                      BOB
          The answer is
          42.

(MORE)
3.
"""
    assert importText(tmp_path, text) == [
        (screenplay.SCENE, "INT. LAB - DAY"),
        (screenplay.CHARACTER, "BOB"),
        (screenplay.DIALOGUE, "The answer is"),
        (screenplay.DIALOGUE, "42."),
    ]


def testImportTextEmptyFirstParenthetical(tmp_path) -> None:
    u.init()
    path = tmp_path / "script.txt"
    text = "This is a long line of text that goes past forty five characters."
    path.write_text("    (continuing)\n" + text)

    # set styles by hand in the "Adjust styles" dialog
    def dialog(frame, indents, sceneAction, ignore, auto):
        for indent in indents:
            indent.lt = screenplay.PAREN if indent.indent else auto

        return mock.Mock(**{"ShowModal.return_value": myimport.wx.ID_OK})

    with mock.patch.object(myimport, "ImportDlg", side_effect=dialog):
        lines = myimport.importTextFile(str(path), mock.Mock())

    assert [line.text for line in lines] == [text]


def testImportFountain(tmp_path) -> None:
    u.init()
    path = tmp_path / "script.fountain"
    path.write_text(
        "CUT TO:\n\nINT. LAB - DAY #4#\n    \n@McCLANE\n(beat,\nthen)\n"
        "Line one.\n[[check]]\nLine two.\n\t\n!BANG\nA door slams.\n\nTHE END",
        encoding="utf-8-sig",
    )
    options = [mock.Mock(selected=s) for s in (True, False, True, True)]

    with mock.patch.object(
        myimport.misc, "CheckBoxItem", side_effect=options
    ), mock.patch.object(myimport.misc, "CheckBoxDlg") as dlg:
        dlg.return_value.ShowModal.return_value = myimport.wx.ID_OK
        lines, _ = myimport.importFountain(str(path), mock.Mock(), [[]])

    assert [(line.lt, line.text) for line in lines if line.text] == [
        (screenplay.TRANSITION, "CUT TO:"),
        (screenplay.SCENE, "INT. LAB - DAY"),
        (screenplay.CHARACTER, "McCLANE"),
        (screenplay.PAREN, "(beat,"),
        (screenplay.PAREN, "then)"),
        (screenplay.DIALOGUE, "Line one."),
        (screenplay.NOTE, "check"),
        (screenplay.DIALOGUE, "Line two."),
        (screenplay.ACTION, "BANG"),
        (screenplay.ACTION, "A door slams."),
        (screenplay.ACTION, "THE END"),
    ]
