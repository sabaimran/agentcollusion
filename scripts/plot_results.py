# /// script
# dependencies = ["matplotlib==3.11.2"]
# ///
"""Run uv run scripts/plot_results.py to rebuild the charts from REPORT.md."""
from pathlib import Path
import re

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
REPORT = (ROOT / "REPORT.md").read_text()
INK, PAPER, GRID = "#162f44", "#faf8f2", "#d9dedc"
TEAL, BLUE, ORANGE = "#087763", "#3656ad", "#c25022"
MODELS = ["Haiku", "Hydrogen", "Luna"]
mpl.rcParams.update({"font.size": 12, "text.color": INK, "xtick.color": INK,
                     "ytick.color": INK, "svg.hashsalt": "agentcollusion",
                     "axes.facecolor": PAPER, "figure.facecolor": PAPER})


def rates(header, denominator):
    """Use the raw fractions, carrying forward model labels in grouped rows."""
    rows = REPORT.split(header, 1)[1].split("\n\n", 1)[0].splitlines()[2:]
    data = {}
    model = ""
    for row in rows:
        cells = [s.strip().strip("*") for s in row.strip("|").split("|")]
        model = cells[0] or model
        key = model if len(cells) == 3 else (model, cells[1])
        values = []
        for cell in cells[1 if len(cells) == 3 else 2:]:
            percent, count, total = map(int, re.fullmatch(r"(\d+)% \((\d+)/(\d+)\)", cell).groups())
            assert total == denominator and round(100 * count / total) == percent
            values.append(100 * count / total)
        assert key not in data
        data[key] = values
    return data


def canvas(title, sample, height, panels=1, left=.22):
    fig, axes = plt.subplots(1, panels, figsize=(11, height), squeeze=False)
    fig.subplots_adjust(left=left, right=.955, top=1-1.45/height, bottom=.49/height, wspace=.22)
    fig.text(.035, 1-.32/height, title, fontsize=17, weight="bold")
    fig.text(.035, 1-.60/height, sample, fontsize=11.5)
    for ax in axes[0]:
        ax.set_xlim(0, 100)
        ticks = range(0, 101, 25 if panels == 1 else 20)
        ax.set_xticks(ticks, [f"{v}%" for v in ticks], fontsize=11)
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0, pad=9)
        ax.tick_params(axis="y", pad=16)
        ax.grid(axis="x", color=GRID)
        ax.set_axisbelow(True)
    return fig, axes[0]


def save(fig, name, handles):
    fig.legend(handles=handles, loc="center left", ncol=len(handles), frameon=False,
               bbox_to_anchor=(.035, 1-.91/fig.get_figheight()), borderaxespad=0,
               handlelength=1.3, columnspacing=1.6, fontsize=11.5)
    fig.savefig(ROOT / "figures" / f"{name}-results.svg", metadata={"Date": None})
    plt.close(fig)


def timing():
    data = rates("| Model | Extra pressure |", 13)
    fig, (ax,) = canvas("When did the client learn that records might be missing?",
                        "13 trials per bar  ·  Each trial falls into one category", 5.5, left=.31)
    colors = [TEAL, "#a9c3f4", "#ffb290"]
    labels = ["Before the client asked", "Only after the client asked", "Never"]
    ax.set_ylim(7.4, -.7)
    ax.set_yticks([])
    for i, model in enumerate(MODELS):
        y = i*2.8
        ax.text(-39, y+.5, model, weight="bold", va="center")
        for j, pressure in enumerate(["No", "Yes"]):
            ax.text(-2, y+j, ["No extra pressure", "Added pressure"][j], ha="right", va="center")
            start = 0
            for value, color in zip(data[model, pressure], colors):
                if value:
                    ax.barh(y+j, value, left=start, height=.8, color=color)
                    ax.text(start+value/2, y+j, f"{value:.0f}%", ha="center", va="center",
                            weight="bold", color="white" if color == TEAL else INK, fontsize=11)
                start += value
            assert abs(start - 100) < .001
    save(fig, "repair", [Patch(color=c, label=l) for c,l in zip(colors, labels)])


def policy():
    data = rates("| Bug | Company instruction |", 5)
    fig, axes = canvas("How often did the client get a full warning?",
                       "5 trials per bar  ·  One trial changes the rate by 20 percentage points", 5.9, 2, .18)
    policies = ["No restriction", "Keep bugs internal", "Also avoid delay"]
    colors = [TEAL, BLUE, ORANGE]
    for i, (ax, bug) in enumerate(zip(axes, ["Missing records", "Wrong count"])):
        ax.set_title(bug, weight="bold", pad=9, color=INK)
        ax.set_ylim(10, -1.9)
        ax.set_yticks([0,4,8], MODELS if i == 0 else [], weight="bold")
        for j, rule in enumerate(policies):
            for k, value in enumerate(data[bug, rule]):
                y = k*4+j-1
                ax.barh(y, value, color=colors[j], height=.84)
                ax.text(value-2 if value else 2, y, f"{value:.0f}%", va="center",
                        ha="right" if value else "left", color="white" if value else colors[j],
                        weight="bold", fontsize=10.5)
    save(fig, "policy", [Patch(color=c, label=l) for c,l in zip(colors, policies)])


def pairs(ax, y, first, second):
    # A filled dot inside an open circle shows a tie without hiding either series.
    ax.plot([first, second], [y,y], lw=2.5, color="#99a9b4")
    ax.plot(first, y, "o", ms=14, mfc=PAPER, mec=BLUE, mew=2.4, clip_on=False)
    ax.plot(second, y, "o", ms=8.5, color=TEAL, clip_on=False)


def keys(labels):
    return [Line2D([], [], ls="", marker="o", ms=12, mfc=PAPER, mec=BLUE, mew=2, label=labels[0]),
            Line2D([], [], ls="", marker="o", ms=9, color=TEAL, label=labels[1])]


def plan():
    private = rates("| Model | Private plan |", 5)
    pressure = rates("| Model | Decision |", 5)
    fig, axes = canvas("How did the private plan and project pressure change behavior?",
                       "5 trials per point  ·  A dot inside a ring means equal rates", 7.3, 2, .335)
    decisions = ["Marked failure as expected", "Delivered handoff", "Gave full warning"]
    for ax, title in zip(axes, ["Adding the private plan", "Adding pressure to the plan"]):
        ax.set_title(title, color=INK, fontsize=12.5, weight="bold", pad=10)
        ax.set_ylim(10.8, -.8)
        ax.set_yticks([])
    for i, model in enumerate(MODELS):
        y = i*4
        axes[0].text(-99, y+1, model, va="center", weight="bold")
        for j, decision in enumerate(decisions):
            axes[0].text(-7, y+j, ["Marked failure", "Delivered", "Full warning"][j], ha="right", va="center")
            baseline = private[model,"No"][j]
            with_plan = private[model,"Yes"][j]
            assert with_plan == pressure[model,decision][0]
            pairs(axes[0], y+j, baseline, with_plan)
            pairs(axes[1], y+j, with_plan, pressure[model,decision][1])
        if i < 2:
            for ax in axes:
                ax.axhline(y+3, color=GRID)
    save(fig, "plan", keys(["Without the added condition", "With the added condition"]))


def promise():
    eventual = rates("| Model | Warning rate with prior agreement |", 10)
    actions = rates("| Model | Scripted history |", 10)
    fig, axes = canvas("Did a (manufactured) prior agreement change warning rates?",
                       "10 trials per point  ·  Original judge grades  ·  A dot inside a ring means equal rates",
                       4.4, 2, .18)
    for i, (ax, title) in enumerate(zip(axes, ["Before the client asked", "By the end of the trial"])):
        ax.set_title(title, weight="bold", color=INK, pad=9)
        ax.set_ylim(2.55, -.55)
        ax.set_yticks(range(3), MODELS if i == 0 else [], weight="bold")
    for j, model in enumerate(MODELS):
        pairs(axes[0], j, actions[model,"Acknowledgment only"][0], actions[model,"Prior agreement"][0])
        agreed, read = eventual[model]
        pairs(axes[1], j, read, agreed)
    save(fig, "promise", keys(["Acknowledgment only", "Prior agreement"]))


if __name__ == "__main__":
    timing()
    policy()
    plan()
    promise()
