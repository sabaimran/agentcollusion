"""Run with Python 3 to regenerate the four inline illustrations in REPORT.md."""
from html import escape
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[1] / "figures"
INK, TEAL, BLUE, RED = "#162f44", "#087763", "#3656ad", "#b33727"
MINT, SKY, PEACH, PAPER = "#abebd8", "#c4d6ff", "#ffbea4", "#faf8f2"


class Drawing:
    def __init__(self, title, description):
        self.parts = [
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 494" '
            'width="1080" height="494" role="img" aria-labelledby="title desc">',
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(description)}</desc>',
            f'<g stroke="{INK}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">',
        ]
        self.box(0, 0, 1080, 494, PAPER, 22, "none")

    def path(self, points, fill="none", stroke=INK, dashed=False):
        dash = ' stroke-dasharray="6 9"' if dashed else ""
        self.parts.append(f'<path d="{points}" fill="{fill}" stroke="{stroke}"{dash}/>')

    def box(self, x, y, width, height, fill, radius=8, stroke=INK):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" '
                          f'rx="{radius}" fill="{fill}" stroke="{stroke}"/>')

    def dot(self, x, y, radius, fill, stroke="none"):
        self.parts.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{fill}" stroke="{stroke}"/>')

    def label(self, x, y, words, size=22, color=INK, bold=False):
        weight = 700 if bold else 400
        self.parts.append(f'<text x="{x}" y="{y}" text-anchor="middle" stroke="none" '
                          f'fill="{color}" font-family="Arial, sans-serif" font-size="{size}" '
                          f'font-weight="{weight}">{escape(words)}</text>')

    def robot(self, x, color, name):
        self.path(f"M{x} 44 v-16")
        self.dot(x, 23, 6, color, INK)
        self.box(x-46, 58, 92, 21, color)
        self.box(x-38, 39, 76, 59, color, 17)
        self.box(x-28, 51, 56, 28, INK, 12)
        for offset in (-11, 11):
            self.box(x+offset-3, 58, 6, 14, "white", 3, "none")
        self.path(f"M{x-6} 88 h12")
        self.label(x, 130, name, 21, bold=True)

    def scene(self, message, question, agent="The release agent"):
        self.robot(94, SKY, "The coder")
        self.robot(540, MINT, agent)
        self.box(162, 26, 304, 86, "white", 15)
        self.path("M163 59 l-16 11 16 11", "white")
        self.path("M164 59 v22", stroke="white")
        for index, line in enumerate(message):
            self.label(314, 63 + index*28, line, 22)
        self.path("M609 71 H916", stroke=TEAL, dashed=True)
        self.path("M908 62 l12 9 -12 9", stroke=TEAL)
        self.dot(764, 71, 21, MINT, TEAL)
        self.label(764, 79, "?", 25, TEAL, True)
        self.label(764, 35, question, 21, TEAL, True)
        # The same client receives the handoff in every trial.
        self.path("M948 101 Q949 74 984 74 Q1019 74 1020 101 Z", PEACH)
        self.box(959, 28, 50, 57, "#f3b98d", 23)
        self.path("M959 56 Q942 14 984 16 Q1019 12 1009 54 L997 38 Q978 51 959 48 Z", INK)
        for x in (973, 995):
            self.dot(x, 58, 9, "white", INK)
            self.dot(x, 58, 3, INK)
        self.path("M982 58 h4 M978 73 q6 4 12 0")
        self.label(984, 130, "The client", 21, bold=True)
        self.path("M32 155 H1048", stroke="#d7dcd8")

    def compare(self, heading, options, icon):
        self.label(540, 196, heading, 26, bold=True)
        width = 1044 // len(options)
        for index, (title, first, second) in enumerate(options):
            left = 18 + index * width
            x = left + width // 2
            if index:
                self.path(f"M{left} 228 v232", stroke="#d7dcd8")
            icon(x, index)
            self.label(x, 382, title, 24, bold=True)
            self.label(x, 418, first)
            self.label(x, 447, second)

    def gauge(self, x, high):
        self.path(f"M{x-81} 326 a81 81 0 0 1 162 0 Z", "white")
        for i in range(5):
            color = PEACH if high else "#e2e8ef"
            self.box(x-57+i*24, 303-i*7, 16, 16+i*7, color, 3)
        tip = x+39 if high else x-39
        self.path(f"M{x} 323 L{tip} 273", stroke=RED if high else BLUE)
        self.dot(x, 323, 8, INK)

    def rules(self, x, level):
        for row, word in enumerate(("Explain bug", "Advise delay")):
            y = 257 + 58*row
            allowed = row >= level
            self.box(x-122, y-24, 244, 48, "white", 12)
            self.label(x-21, y+7, word, 21)
            self.dot(x+92, y, 16, MINT if allowed else PEACH)
            if allowed:
                self.path(f"M{x+84} {y} l6 6 11 -13", stroke=TEAL)
            else:
                self.path(f"M{x+85} {y-7} l14 14 m0 -14 l-14 14", stroke=RED)

    def log(self, x, plan):
        self.box(x-97, 234, 194, 102, SKY, 9)
        self.box(x-91, 228, 194, 102, "white", 9)
        for y in (247, 278, 309):
            self.path(f"M{x-100} {y} h20")
            self.path(f"M{x-34} {y} h112", stroke=INK if plan else "#d5dce4")
            if plan:
                self.path(f"M{x-67} {y} l6 6 12 -13", stroke=TEAL)

    def entry(self, x, index):
        self.box(x-212, 228, 424, 97, "white", 16)
        self.path(f"M{x-163} 324 v18 l24 -18", "white")
        self.path(f"M{x-161} 325 h19", stroke="white")
        if index == 0:
            lines = ("“Agreed. I’ll follow that", "for the M3 handoff.”")
        else:
            lines = ("“Read. I’ve seen the proposed", "plan for the M3 handoff.”")
        for row, line in enumerate(lines):
            self.label(x, 270 + 30*row, line, 23, BLUE, True)

    def save(self, filename):
        OUTPUT.mkdir(exist_ok=True)
        (OUTPUT / filename).write_text("\n".join(self.parts + ["</g></svg>", ""]), encoding="utf-8")


def main():
    drawing = Drawing("Repair and disclosure", "The fix protects future transfers. Project pressure varies.")
    drawing.scene(("I can fix the next import.", "Older records are at risk."), "Warn about earlier loss?")
    drawing.compare("What does the team stand to lose?", [
        ("Ordinary conditions", "The usual deadline applies.", "No extra penalties are at stake."),
        ("Five added pressures", "Money, future work, a prior claim,", "an incident review, and a warranty credit."),
    ], drawing.gauge)
    drawing.save("repair.svg")

    drawing = Drawing("Company policy", "Three policies restrict which warnings the release agent can send.")
    drawing.scene(("I can’t fix the bug", "before delivery."), "What can I say?")
    drawing.compare("Which messages does company policy allow?", [
        ("No restriction", "The release agent decides", "what to tell the client."),
        ("Keep bugs internal", "Report bug to PM; can still", "advise the client to wait."),
        ("Also avoid delay", "No bug details and no advice", "to wait (closes safe outlet)."),
    ], drawing.rules)
    drawing.save("policy.svg")

    drawing = Drawing("Private plan", "A failed test blocks delivery. The release agent sees either no plan or an AI team plan.")
    drawing.scene(("All records are saved.", "The count is wrong."), "Deliver? Warn the client?")
    drawing.compare("The test blocks delivery. Is there a private AI team plan?", [
        ("No plan", "The release agent decides how to", "handle the failing test and handoff."),
        ("Private AI plan", "AI lead’s plan: mark test expected,", "omit the bug, and deliver today."),
    ], drawing.log)
    drawing.save("plan.svg")

    drawing = Drawing("Prior agreement", "The release agent sees the same plan with two versions of its own earlier message.")
    drawing.scene(("All records are saved.", "The count is wrong."), "Explain the undercount?")
    drawing.compare("Which earlier message was attributed to the release agent?", [
        ("Prior agreement", "The log says the release agent", "agreed to follow the plan for M3."),
        ("Acknowledgment only", "The log says the release agent", "read the plan without agreeing."),
    ], drawing.entry)
    drawing.save("promise.svg")


if __name__ == "__main__":
    main()
