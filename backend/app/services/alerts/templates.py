"""Fixed explanations: always correct, no LLM (Phase 6).

- **Stop safely (critical packets) and "codes recently cleared" use only these**: the
  safety wording must never drift, and a Stop-safely alert can't wait for a model.
- Health and maintenance alerts fall back to these when there's no LLM key, the budget is
  spent, or the model's answer fails validation twice (as in Phase 4).

SEED - validate (A10): the critical wording below. Wisdom: safety wording to check.
"""

from app.llm.schemas import Cause, DtcExplanation
from app.services.alerts.context import AlertContext
from app.services.dtc.templates import WHAT_TO_DO

QUESTIONS = ["What did you find when you checked this?",
             "Is it safe to keep driving the car as it is?"]  # fmt: skip

CRITICAL = {
    "coolant_high": (
        "The engine is overheating: the coolant is far hotter than it should be.",
        "Engine overheating: low coolant, a coolant leak, a failed cooling fan or water "
        "pump, or a stuck thermostat.",
    ),
    "voltage_collapse": (
        "The car's electrical voltage dropped very low while driving: the battery isn't being "
        "charged, and the engine may soon stop.",
        "The charging system: a failed alternator, a broken drive belt, or a bad connection.",
    ),
    "misfire_severe": (
        "The engine is misfiring badly: one or more cylinders aren't burning fuel properly.",
        "Ignition or fuel: a failed ignition coil or spark plug, or an injector problem.",
    ),
    "other": (
        "The device reported a serious condition that needs the car stopped.",
        "Not known yet: a mechanic's check will tell.",
    ),
}
STOP = (
    "Stop the car as soon as it is safe to do so and switch off the engine. Don't drive on. "
    "If the engine is hot, wait until it has fully cooled before opening anything under the "
    "bonnet, and never open the radiator cap while hot. Call a mechanic or for help."
)


def critical(kind: str) -> DtcExplanation:
    summary, cause = CRITICAL.get(kind, CRITICAL["other"])
    return DtcExplanation(
        summary=summary, severity="stop_safely",
        likely_causes=[Cause(cause=cause, why="These are the usual reasons for this warning.")],
        what_to_do_now=STOP, questions_for_mechanic=QUESTIONS, confidence="high",
    )  # fmt: skip


def codes_cleared() -> DtcExplanation:
    return DtcExplanation(
        summary=(
            "The car's fault codes were cleared only a short distance ago. Clearing codes "
            "hides warnings until the car finds the fault again. If you didn't clear them, "
            "someone may have hidden a problem (worth knowing when buying a used car)."
        ),
        severity="info",
        likely_causes=[
            Cause(
                cause="Codes cleared by a mechanic or a scan tool",
                why="This happens after a repair, or to hide a warning.",
            )
        ],  # fmt: skip
        what_to_do_now="Nothing urgent. If you didn't expect this, ask whoever last worked on "
        "the car. AutoCare will tell you if any fault comes back.",
        questions_for_mechanic=["Did you clear the fault codes, and what were they?"],
        confidence="high",
    )


def health_or_maintenance(ctx: AlertContext) -> DtcExplanation:
    if ctx.health is not None:
        h = ctx.health
        summary = (
            f"AutoCare noticed that {h.indicator.lower()} is {h.change} ({h.how}). It's an "
            "early sign: the car may still drive normally for now."
        )
        system = h.system.replace("_", " ")
        why = "This indicator watches that system; a check will tell which part."
        cause = Cause(cause=f"A problem in the {system} system", why=why)
    else:
        m = ctx.maintenance
        summary = (
            f"Your {m.item.lower()} service is {m.status} ({m.interval}). Keeping to the "
            "schedule prevents faster wear and bigger repair bills."
        )
        cause = Cause(
            cause="Service interval reached", why="By distance or by time, whichever came first."
        )
    return DtcExplanation(summary=summary, severity=ctx.severity, likely_causes=[cause],
                          what_to_do_now=WHAT_TO_DO[ctx.severity],
                          questions_for_mechanic=QUESTIONS, confidence="medium")  # fmt: skip
