"""Support for Roborock map rotation select entities."""

from __future__ import annotations

from homeassistant.components.roborock.coordinator import RoborockDataUpdateCoordinator
from homeassistant.components.roborock.entity import RoborockCoordinatedEntityV1
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CONF_ROOM_OUTLINE_MODES,
    DEFAULT_MAP_ROTATION,
    DEFAULT_ROOM_OUTLINE_MODE,
    MAP_ROTATION_OPTIONS,
    ROOM_OUTLINE_MODE_OPTIONS,
    map_key,
    set_map_rotation,
    signal_map_refresh,
    signal_set_room_outline_mode,
    signal_set_rotation,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up rotation Select entities (one per map)."""
    added: set[tuple[str, int]] = set()

    @callback
    def _async_add_new_maps() -> None:
        """Add a select for every map that has appeared since the last check.

        Mirrors the image platform: home data may still be empty when this
        runs, in which case the affected device would get no rotation select
        until the config entry is reloaded by hand. See image.py for details.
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
                entities.extend(
                    [
                        RoborockMapRotationSelect(
                            config_entry=config_entry,
                            unique_id=f"{coord.duid_slug}_map_rotation_{map_info.map_flag}",
                            coordinator=coord,
                            map_flag=map_info.map_flag,
                            map_name=map_info.name,
                        ),
                        RoborockMapOutlineSelect(
                            config_entry=config_entry,
                            unique_id=(
                                f"{coord.duid_slug}_room_outline_mode_"
                                f"{map_info.map_flag}"
                            ),
                            coordinator=coord,
                            map_flag=map_info.map_flag,
                            map_name=map_info.name,
                        ),
                    ]
                )
        if entities:
            async_add_entities(entities)

    _async_add_new_maps()

    for coord in config_entry.runtime_data:
        config_entry.async_on_unload(coord.async_add_listener(_async_add_new_maps))


class RoborockMapRotationSelect(RoborockCoordinatedEntityV1, RestoreEntity, SelectEntity):
    """Select entity to control map rotation."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "rotation"

    def __init__(
        self,
        config_entry: ConfigEntry,
        unique_id: str,
        coordinator: RoborockDataUpdateCoordinator,
        map_flag: int,
        map_name: str,
    ) -> None:
        """Initialize rotation select."""
        RoborockCoordinatedEntityV1.__init__(self, unique_id, coordinator)

        self.config_entry = config_entry
        self.map_flag = map_flag
        self.rotation_key = map_key(coordinator.duid_slug, map_flag)

        if not map_name:
            map_name = f"Map {map_flag}"

        self._attr_name = f"{map_name} rotation"
        self._attr_options = [str(v) for v in MAP_ROTATION_OPTIONS]
        self._attr_current_option = str(DEFAULT_MAP_ROTATION)

    async def async_added_to_hass(self) -> None:
        """Restore previous rotation setting and store in hass.data."""
        await super().async_added_to_hass()

        if (last := await self.async_get_last_state()) is not None:
            if last.state in self._attr_options:
                self._attr_current_option = last.state

        set_map_rotation(
            self.hass,
            self.config_entry.entry_id,
            self.rotation_key,
            int(self._attr_current_option),
        )

        self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                signal_set_rotation(self.config_entry.entry_id, self.rotation_key),
                self._handle_set_rotation,
            )
        )

    async def async_select_option(self, option: str) -> None:
        """Handle user selecting a rotation option."""
        self._apply_rotation(option)

    @callback
    def _handle_set_rotation(self, rotation: int) -> None:
        """Apply a rotation requested by the options flow's adjust step."""
        self._apply_rotation(str(rotation))

    @callback
    def _apply_rotation(self, option: str) -> None:
        """Set the rotation, persist it, and refresh the map image."""
        if option not in self._attr_options:
            return

        self._attr_current_option = option

        set_map_rotation(
            self.hass, self.config_entry.entry_id, self.rotation_key, int(option)
        )

        async_dispatcher_send(
            self.hass,
            signal_map_refresh(self.config_entry.entry_id, self.rotation_key),
        )

        self.async_write_ha_state()


class RoborockMapOutlineSelect(
    RoborockCoordinatedEntityV1, SelectEntity
):
    """Select entity to control generated room outline detail."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "room_outline_mode"

    def __init__(
        self,
        config_entry: ConfigEntry,
        unique_id: str,
        coordinator: RoborockDataUpdateCoordinator,
        map_flag: int,
        map_name: str,
    ) -> None:
        """Initialize the room outline select."""
        RoborockCoordinatedEntityV1.__init__(self, unique_id, coordinator)

        self.config_entry = config_entry
        self.map_flag = map_flag
        self.rotation_key = map_key(coordinator.duid_slug, map_flag)
        self._attr_name = f"{map_name or f'Map {map_flag}'} room outline"
        self._attr_options = list(ROOM_OUTLINE_MODE_OPTIONS)
        self._attr_current_option = self.config_entry.options.get(
            CONF_ROOM_OUTLINE_MODES, {}
        ).get(self.rotation_key, DEFAULT_ROOM_OUTLINE_MODE)

    async def async_added_to_hass(self) -> None:
        """Connect the select to options-flow updates."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                signal_set_room_outline_mode(
                    self.config_entry.entry_id, self.rotation_key
                ),
                self._apply_mode,
            )
        )

    async def async_select_option(self, option: str) -> None:
        """Persist the selected room outline mode."""
        if option not in self._attr_options:
            return

        self._attr_current_option = option
        options = dict(self.config_entry.options)
        modes = dict(options.get(CONF_ROOM_OUTLINE_MODES, {}))
        modes[self.rotation_key] = option
        options[CONF_ROOM_OUTLINE_MODES] = modes
        self.hass.config_entries.async_update_entry(
            self.config_entry, options=options
        )
        self.async_write_ha_state()

    @callback
    def _apply_mode(self, option: str) -> None:
        """Reflect a change made from the options flow."""
        if option in self._attr_options:
            self._attr_current_option = option
            self.async_write_ha_state()
