"""Support for Roborock map border-trimming switch entities."""

from __future__ import annotations

from typing import Any

from homeassistant.components.roborock.coordinator import RoborockDataUpdateCoordinator
from homeassistant.components.roborock.entity import RoborockCoordinatedEntityV1
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    DEFAULT_TRIM_BORDER,
    get_map_trim,
    map_key,
    set_map_trim,
    signal_map_refresh,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up border-trimming Switch entities (one per map)."""
    added: set[tuple[str, int]] = set()

    @callback
    def _async_add_new_maps() -> None:
        """Add a switch for every map that has appeared since the last check.

        Mirrors the image and select platforms: home data may still be empty
        when this runs. See image.py for details.
        """
        entities = []
        for coord in config_entry.runtime_data:
            if (home := coord.properties_api.home) is None:
                continue
            for map_info in (home.home_map_info or {}).values():
                key = (coord.duid_slug, map_info.map_flag)
                if key in added:
                    continue
                added.add(key)
                entities.append(
                    RoborockMapTrimSwitch(
                        config_entry=config_entry,
                        unique_id=f"{coord.duid_slug}_map_trim_border_{map_info.map_flag}",
                        coordinator=coord,
                        map_flag=map_info.map_flag,
                        map_name=map_info.name,
                    )
                )
        if entities:
            async_add_entities(entities)

    _async_add_new_maps()

    for coord in config_entry.runtime_data:
        config_entry.async_on_unload(coord.async_add_listener(_async_add_new_maps))


class RoborockMapTrimSwitch(RoborockCoordinatedEntityV1, RestoreEntity, SwitchEntity):
    """Switch to trim the empty background around a map."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "trim_border"

    def __init__(
        self,
        config_entry: ConfigEntry,
        unique_id: str,
        coordinator: RoborockDataUpdateCoordinator,
        map_flag: int,
        map_name: str,
    ) -> None:
        """Initialize trim switch."""
        RoborockCoordinatedEntityV1.__init__(self, unique_id, coordinator)

        self.config_entry = config_entry
        self.map_flag = map_flag
        self.rotation_key = map_key(coordinator.duid_slug, map_flag)

        if not map_name:
            map_name = f"Map {map_flag}"

        self._attr_name = f"{map_name} trim border"
        self._attr_is_on = DEFAULT_TRIM_BORDER

    async def async_added_to_hass(self) -> None:
        """Restore previous setting and store it in hass.data."""
        await super().async_added_to_hass()

        if (last := await self.async_get_last_state()) is not None:
            self._attr_is_on = last.state == STATE_ON

        set_map_trim(
            self.hass,
            self.config_entry.entry_id,
            self.rotation_key,
            self._attr_is_on,
        )
        self.async_write_ha_state()

        if self._attr_is_on != DEFAULT_TRIM_BORDER:
            # The image entity may already have rendered with the default.
            self._refresh_map()

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Trim the empty border."""
        self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Keep the full map canvas."""
        self._apply(False)

    @callback
    def _apply(self, trim: bool) -> None:
        """Set the option, persist it, and refresh the map image."""
        self._attr_is_on = trim
        set_map_trim(self.hass, self.config_entry.entry_id, self.rotation_key, trim)
        self._refresh_map()
        self.async_write_ha_state()

    @callback
    def _refresh_map(self) -> None:
        async_dispatcher_send(
            self.hass,
            signal_map_refresh(self.config_entry.entry_id, self.rotation_key),
        )
