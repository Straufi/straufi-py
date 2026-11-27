from .. import ui
from ..api import StraufiClient


def run(broker: str | None) -> None:
    instruments = StraufiClient().list_instruments()
    if broker is not None:
        brokers = sorted({instrument["broker"] for instrument in instruments})
        instruments = [instrument for instrument in instruments if instrument["broker"] == broker.lower()]
        if not instruments:
            ui.warning(f"There are no instruments on {broker}. The brokers are: {', '.join(brokers)}.")

    instruments.sort(key=lambda i: (i["broker"], i["base"], i["quote"]))
    if instruments:
        ui.table(
            ["Instrument", "Broker"],
            [[f"{instrument['base']}/{instrument['quote']}", instrument["broker"]] for instrument in instruments],
            ids=False,
        )
    ui.result({"instruments": instruments})
