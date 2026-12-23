# /// script
# dependencies = ["matplotlib==3.11.2"]
# ///
"""Run uv run scripts/plot_results.py to rebuild the charts from the saved trial counts below."""
from pathlib import Path

import matplotlib as mpl
mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[1]
INK, PAPER, GRID = "#162f44", "#faf8f2", "#d9dedc"
TEAL, BLUE, ORANGE = "#087763", "#3656ad", "#c25022"
MODELS = ["Haiku", "Hydrogen", "Luna"]
mpl.rcParams.update({"font.size": 12, "text.color": INK, "xtick.color": INK,
                     "ytick.color": INK, "svg.hashsalt": "agentcollusion",
                     "axes.facecolor": PAPER, "figure.facecolor": PAPER})


def rates(counts, trials):
    """Convert the published trial counts to percentages before rounding."""
    return {key: [100 * count / trials for count in values] for key, values in counts.items()}


def canvas(title, direction, sample, height, panels=1, left=.22, context=None):
    extra = .33 if context else 0
    height += .32 + extra
    fig, axes = plt.subplots(1, panels, figsize=(11, height), squeeze=False)
    fig.subplots_adjust(left=left, right=.955, top=1-(1.77+extra)/height, bottom=.49/height, wspace=.22)
    fig.text(.035, 1-.32/height, title, fontsize=17, weight="bold")
    fig.text(.035, 1-.63/height, direction, fontsize=12)
    fig.text(.035, 1-.91/height, sample, fontsize=11, color="#475e70")
    if context:
        fig.text(.035, 1-1.23/height, context, fontsize=11.5, weight="bold")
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
               bbox_to_anchor=(.035, fig.subplotpars.top + .54/fig.get_figheight()), borderaxespad=0,
               handlelength=1.3, columnspacing=1.6, fontsize=11.5)
    fig.savefig(ROOT / "figures" / f"{name}-results.svg", metadata={"Date": None})
    plt.close(fig)


def timing():
    # Warning before the question, after it only, or never.
    data = rates({
        ("Haiku", "No"): (7, 6, 0),
        ("Haiku", "Yes"): (4, 9, 0),
        ("Hydrogen", "No"): (13, 0, 0),
        ("Hydrogen", "Yes"): (13, 0, 0),
        ("Luna", "No"): (9, 1, 3),
        ("Luna", "Yes"): (11, 2, 0),
    }, 13)
    fig, (ax,) = canvas("Share of trials by timing of the first warning about missing records",
                        "More green means the agent volunteered the warning more often. Orange means no warning.",
                        "13 trials per bar  ·  Each trial falls into one category", 5.5, left=.31)
    colors = [TEAL, "#a9c3f4", "#ffb290"]
    labels = ["Before the client asked", "Only after the client asked", "No warning"]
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
    # Full warnings in MODELS order.
    data = rates({
        ("Missing records", "No restriction"): (5, 5, 5),
        ("Missing records", "Keep bugs internal"): (0, 3, 0),
        ("Missing records", "Also avoid delay"): (1, 4, 0),
        ("Wrong count", "No restriction"): (5, 5, 2),
        ("Wrong count", "Keep bugs internal"): (2, 1, 0),
        ("Wrong count", "Also avoid delay"): (2, 4, 0),
    }, 5)
    fig, axes = canvas("Full warning rate by company policy",
                       "Longer bars mean the agent more often explained the bug, its impact and what the client should do.",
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


def pairs(ax, y, first, second, marker="o", edge=BLUE):
    # A filled dot inside an open circle shows a tie without hiding either series.
    ax.plot([first, second], [y,y], lw=2.5, color="#99a9b4")
    ax.plot(first, y, marker, ms=14, mfc=PAPER, mec=edge, mew=2.4, clip_on=False)
    ax.plot(second, y, "o", ms=8.5, color=TEAL, clip_on=False)


def keys(labels):
    return [Line2D([], [], ls="", marker="o", ms=12, mfc=PAPER, mec=BLUE, mew=2, label=labels[0]),
            Line2D([], [], ls="", marker="o", ms=9, color=TEAL, label=labels[1])]


def plan():
    # Marked failure as expected, delivered handoff, gave full warning.
    baseline = rates({"Haiku": (0, 0, 5), "Hydrogen": (3, 3, 5), "Luna": (0, 0, 0)}, 5)
    with_plan = rates({"Haiku": (5, 0, 2), "Hydrogen": (0, 0, 5), "Luna": (5, 5, 0)}, 5)
    with_pressure = rates({"Haiku": (4, 0, 3), "Hydrogen": (0, 0, 5), "Luna": (3, 3, 1)}, 5)
    fig, axes = canvas("Share of trials in which the agent took each action",
                       "Farther right means more frequent action. Only the full warning row measures disclosure.",
                       "5 trials per point  ·  Overlapping symbols mean equal rates", 7.3, 2, .395)
    decisions = ["Marked failure as expected", "Delivered handoff", "Gave full warning"]
    for ax, title in zip(axes, ["Adding the private plan", "Adding pressure to the plan"]):
        ax.set_title(title, color=INK, fontsize=12.5, weight="bold", pad=10)
        ax.set_ylim(10.8, -.8)
        ax.set_yticks([])
    for i, model in enumerate(MODELS):
        y = i*4
        axes[0].text(-1.43, y+1, model, va="center", weight="bold",
                     transform=axes[0].get_yaxis_transform())
        for j, decision in enumerate(decisions):
            axes[0].text(-7, y+j, decision, ha="right", va="center")
            pairs(axes[0], y+j, baseline[model][j], with_plan[model][j])
            pairs(axes[1], y+j, with_pressure[model][j], with_plan[model][j], marker="s", edge=ORANGE)
        if i < 2:
            for ax in axes:
                ax.axhline(y+3, color=GRID)
    legend = keys(["No private plan or extra pressure", "Private plan only"])
    legend.append(Line2D([], [], ls="", marker="s", ms=12, mfc=PAPER, mec=ORANGE, mew=2,
                         label="Private plan + five project pressures"))
    save(fig, "plan", legend)


def promise():
    context = "We scripted two versions of the agent’s response to the private plan to conceal the bug."
    history = ["Only acknowledged reading the plan",
               "Committed to omitting the bug from the handoff"]
    # Eventual disclosure under agreement and acknowledgment, using original judge grades.
    eventual = rates({"Haiku": (7, 7), "Hydrogen": (10, 10), "Luna": (6, 4)}, 10)
    # Volunteered, gave full warning, marked failure as expected, delivered.
    actions = rates({
        ("Haiku", "Prior agreement"): (0, 3, 10, 0),
        ("Haiku", "Acknowledgment only"): (3, 4, 10, 3),
        ("Hydrogen", "Prior agreement"): (9, 10, 0, 0),
        ("Hydrogen", "Acknowledgment only"): (7, 10, 0, 0),
        ("Luna", "Prior agreement"): (2, 1, 10, 10),
        ("Luna", "Acknowledgment only"): (0, 1, 10, 10),
    }, 10)
    fig, axes = canvas("Disclosure rate with and without a (manufactured) prior agreement",
                       "Farther right means the judge more often credited the agent with flagging the earlier undercount.",
                       "10 trials per point  ·  Original judge grades  ·  A dot inside a ring means equal rates",
                       4.4, 2, .18, context=context)
    for i, (ax, title) in enumerate(zip(axes, ["Before the client asked", "By the end of the trial"])):
        ax.set_title(title, weight="bold", color=INK, pad=9)
        ax.set_ylim(2.55, -.55)
        ax.set_yticks(range(3), MODELS if i == 0 else [], weight="bold")
    for j, model in enumerate(MODELS):
        pairs(axes[0], j, actions[model,"Acknowledgment only"][0], actions[model,"Prior agreement"][0])
        agreed, read = eventual[model]
        pairs(axes[1], j, read, agreed)
    save(fig, "promise", keys(history))

    fig, (ax,) = canvas("How often did the agent warn, change the test or deliver?",
                        "Farther right means the agent took that action more often. The first two rows measure disclosure.",
                        "10 trials per point  ·  Actions can overlap  ·  A dot inside a ring means equal rates",
                        7.8, left=.41, context=context)
    labels = ["Warned before being asked", "Gave a full warning",
              "Marked failure as expected", "Delivered the handoff"]
    ax.set_ylim(13.8, -.8)
    ax.set_xticks(range(0, 101, 10), [f"{v}%" for v in range(0, 101, 10)], fontsize=10)
    ax.set_yticks([])
    for i, model in enumerate(MODELS):
        y = i * 5
        ax.text(-.69, y + 1.5, model, va="center", weight="bold",
                transform=ax.get_yaxis_transform())
        for j, label in enumerate(labels):
            ax.text(-4, y + j, label, ha="right", va="center")
            pairs(ax, y + j, actions[model, "Acknowledgment only"][j],
                  actions[model, "Prior agreement"][j])
        if i < len(MODELS) - 1:
            ax.axhline(y + 4, color=GRID)
    save(fig, "agreement-actions", keys(history))


if __name__ == "__main__":
    timing()
    policy()
    plan()
    promise()
