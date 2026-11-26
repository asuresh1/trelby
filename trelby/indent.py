# information about one indent level in imported text files.
class Indent:
    def __init__(self, indent):

        # indent level, i.e. spaces at the beginning
        self.indent = indent

        # lines with this indent, leading spaces removed
        self.lines = []

        # assigned line type, or -1 if not assigned yet.
        self.lt = -1

        # how many of the lines start a scene, e.g. with "EXT." or "INT."
        self.sceneStart = 0

        # how many of the lines are transitions, e.g. "CUT TO:"
        self.trans = 0

        # how many of the lines are parentheticals
        self.paren = 0

        # how many of the lines look like character names, and how many of
        # those are followed by a line with this same indent
        self.cue = 0
        self.flatCue = 0

        # how many of the lines follow a character name, i.e. are most
        # likely dialogue
        self.speech = 0
