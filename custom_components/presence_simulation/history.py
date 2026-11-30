import logging
from typing import Any, Dict, List, Optional
from datetime import datetime
from homeassistant.core import HomeAssistant
from homeassistant.components.recorder.history import get_significant_states
from homeassistant.components.recorder import get_instance

_LOGGER = logging.getLogger(__name__)

# Attributes the replay actually uses to rebuild a state (see entity_controller).
# Two consecutive history rows are considered redundant when the state and all
# of these attributes are unchanged, even if other attributes (e.g. linkquality)
# differ. This removes the noise rows that caused the flicker in issue #125.
SIGNIFICANT_ATTRIBUTES = {
    "brightness",
    "color_mode",
    "color_temp",
    "color_temp_kelvin",
    "rgb_color",
    "hs_color",
    "xy_color",
    "current_position",
    "current_tilt_position",
}


class HistoryManager:
    """Handles history fetching and filtering."""

    @staticmethod
    def remove_redundant_states(
        history: Dict[str, List[Any]],
    ) -> Dict[str, List[Any]]:
        """Drop consecutive states with same state and same significant attributes."""
        filtered: Dict[str, List[Any]] = {}
        for entity_id, states in history.items():
            kept: List[Any] = []
            for state in states:
                if kept:
                    prev = kept[-1]
                    if state.state == prev.state and all(
                        state.attributes.get(attr) == prev.attributes.get(attr)
                        for attr in SIGNIFICANT_ATTRIBUTES
                    ):
                        continue
                kept.append(state)
            if kept:
                filtered[entity_id] = kept
                removed = len(states) - len(kept)
                if removed:
                    _LOGGER.debug(
                        "Removed %d redundant states for %s", removed, entity_id
                    )
        return filtered

    @staticmethod
    def filter_cover_positions(
        history: Dict[str, List[Any]], debounce: int
    ) -> Dict[str, List[Any]]:
        """Keep the last reported position in each burst of cover changes.

        Preserve the first (initial) state, non-position events and tilt
        changes. Work on original timestamps, before replay randomization.
        """
        if debounce <= 0:
            return history

        def position(state):
            if state.state == "closed":
                return 0
            if state.state == "open":
                value = state.attributes.get("current_position")
                if isinstance(value, (int, float)) and 0 <= value <= 100:
                    return value
            return None

        filtered = dict(history)
        for entity_id, states in history.items():
            if not entity_id.startswith("cover.") or len(states) < 3:
                continue
            # Walk backwards; the next position report need not itself survive.
            # This also handles movements longer than the debounce interval.
            kept = [True] * len(states)
            next_state = None
            for i in range(len(states) - 1, 0, -1):
                state = states[i]
                current = position(state)
                if current is None:
                    # Motion-only reports are not replayed by the controller.
                    # Unknown/unavailable and covers without position data
                    # break the burst instead of bridging a data gap.
                    if state.state not in ("opening", "closing"):
                        next_state = None
                    continue
                if next_state is not None:
                    gap = (next_state.last_updated - state.last_updated).total_seconds()
                    previous = states[i - 1]
                    tilt = state.attributes.get("current_tilt_position")
                    same_tilt = (
                        tilt == previous.attributes.get("current_tilt_position")
                        == next_state.attributes.get("current_tilt_position")
                    )
                    if 0 <= gap <= debounce and same_tilt:
                        kept[i] = False
                next_state = state
            filtered[entity_id] = [s for i, s in enumerate(states) if kept[i]]
        return filtered

    @staticmethod
    def filter_out_undefined(
        history: Dict[str, List[Any]], filter_out_unavailable: bool
    ) -> Dict[str, List[Any]]:
        """Remove undefined, unknown, and optionally unavailable states."""
        states_to_remove = ["undefined", "unknown"]
        if filter_out_unavailable:
            states_to_remove.append("unavailable")

        filtered: Dict[str, List[Any]] = {}
        for entity_id, states in history.items():
            filtered_states = [
                state for state in states if state.state not in states_to_remove
            ]
            if filtered_states:
                filtered[entity_id] = filtered_states
                _LOGGER.debug('Filtered states for %s: removed %d states', entity_id, len(states) - len(filtered_states))

        return filtered

    @staticmethod
    def get_history(
        hass: HomeAssistant,
        start_time: datetime,
        entity_ids: List[str],
        end_time: Optional[datetime] = None,
    ) -> Dict[str, List[Any]]:
        """Fetch significant states for the given entities and time range."""
        _LOGGER.debug("Getting history from %s to %s for %s", start_time, end_time, entity_ids)
        history = get_significant_states(
            hass=hass,
            start_time=start_time,
            end_time=end_time,
            entity_ids=entity_ids,
            include_start_time_state=True,
            significant_changes_only=False,
        )
        _LOGGER.debug("Raw history: %s", history)
        return history

    @staticmethod
    def fetch_history_sync(
        hass: HomeAssistant,
        start_time: datetime,
        entity_ids: List[str],
    ) -> Dict[str, List[Any]]:
        """Fetch history synchronously (for use in executor)."""
        return get_instance(hass).async_add_executor_job(
            HistoryManager.get_history, hass, start_time, entity_ids
        )
