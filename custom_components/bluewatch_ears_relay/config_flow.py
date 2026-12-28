"""Setup screens for BlueWatch Ears Relay."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.components import bluetooth
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    BooleanSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    EarAuthError,
    EarCertificateError,
    EarClient,
    EarError,
    EarNotBlueWatchError,
    EarPausedError,
    normalize_url,
    without_path,
)
from .const import (
    CONF_DEVICE_NAMES,
    CONF_MIN_RSSI,
    CONF_PAUSED,
    CONF_ROOM_NAMES,
    CONF_SKIP_DEVICES,
    CONF_SKIP_PROXIES,
    DOMAIN,
)
from .relay import listener_names, with_offline
from .rooms import proxy_names

TOKEN_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_ADDRESS = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")


class BlueWatchEarsRelayFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the BlueWatch address and the ear token."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Choose what is sent."""
        return ChooseWhatIsSent()

    def _token_in_use(self, token: str, entry: ConfigEntry | None = None) -> bool:
        """A token belongs to one ear, whatever address BlueWatch is reached by."""
        return any(
            other.data.get(CONF_TOKEN) == token
            for other in self._async_current_entries()
            if entry is None or other.entry_id != entry.entry_id
        )

    async def _check(
        self, url: str, token: str, verify_ssl: bool
    ) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
        """Returns (errors, entry data, BlueWatch's answer)."""
        try:
            url = normalize_url(url)
        except ValueError:
            return {CONF_URL: "invalid_url"}, {}, {}
        token = token.strip()
        if not (token.isascii() and token.isprintable()) or " " in token:
            return {CONF_TOKEN: "invalid_auth"}, {}, {}
        session = async_get_clientsession(self.hass, verify_ssl)
        try:
            try:
                info = await EarClient(session, url, token).hello()
            except EarNotBlueWatchError:
                # Someone may have copied the address of a BlueWatch page.
                if without_path(url) == url:
                    raise
                url = without_path(url)
                info = await EarClient(session, url, token).hello()
        except EarAuthError:
            return {CONF_TOKEN: "invalid_auth"}, {}, {}
        except EarPausedError:
            return {"base": "paused"}, {}, {}
        except EarCertificateError:
            return {CONF_URL: "certificate"}, {}, {}
        except EarNotBlueWatchError:
            return {CONF_URL: "not_bluewatch"}, {}, {}
        except EarError:
            return {CONF_URL: "cannot_connect"}, {}, {}
        return {}, {CONF_URL: url, CONF_TOKEN: token, CONF_VERIFY_SSL: verify_ssl}, info

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """First setup."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, data, info = await self._check(
                user_input[CONF_URL], user_input[CONF_TOKEN], user_input.get(CONF_VERIFY_SSL, True)
            )
            if not errors:
                if self._token_in_use(data[CONF_TOKEN]):
                    return self.async_abort(reason="already_configured")
                await self.async_set_unique_id(f"{data[CONF_URL]}#{info['ear']['id']}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"BlueWatch ear: {info['ear'].get('name', 'Home Assistant')}", data=data
                )
        user_input = user_input or {}
        return self._form(
            "user",
            user_input.get(CONF_URL),
            errors,
            verify_ssl=user_input.get(CONF_VERIFY_SSL, True),
            typed_token=user_input.get(CONF_TOKEN),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or token later."""
        return await self._change("reconfigure", self._get_reconfigure_entry(), user_input)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """BlueWatch no longer accepts the token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token."""
        return await self._change("reauth_confirm", self._get_reauth_entry(), user_input)

    async def _change(self, step: str, entry: Any, user_input: Any) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        saved_verify = entry.data.get(CONF_VERIFY_SSL, True)
        if user_input is not None:
            token = user_input.get(CONF_TOKEN, "").strip()
            if not token and step == "reconfigure":
                token = entry.data[CONF_TOKEN]
            errors, data, info = await self._check(
                user_input[CONF_URL], token, user_input.get(CONF_VERIFY_SSL, saved_verify)
            )
            if not errors:
                unique_id = f"{data[CONF_URL]}#{info['ear']['id']}"
                other = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id)
                if self._token_in_use(data[CONF_TOKEN], entry) or (
                    other and other.entry_id != entry.entry_id
                ):
                    return self.async_abort(reason="already_configured")
                return self.async_update_reload_and_abort(entry, unique_id=unique_id, data=data)
        return self._form(
            step,
            (user_input or entry.data).get(CONF_URL),
            errors,
            verify_ssl=(user_input or {}).get(CONF_VERIFY_SSL, saved_verify),
            typed_token=(user_input or {}).get(CONF_TOKEN),
            token_optional=step == "reconfigure",
        )

    def _form(
        self,
        step: str,
        url: str | None,
        errors: dict[str, str],
        verify_ssl: bool,
        typed_token: str | None = None,
        token_optional: bool = False,
    ) -> ConfigFlowResult:
        url_key = vol.Required(CONF_URL, default=url) if url else vol.Required(CONF_URL)
        # Keep a token that was just typed: left empty, the saved one would be used.
        keep = {"suggested_value": typed_token} if typed_token else None
        token_key = (vol.Optional if token_optional else vol.Required)(CONF_TOKEN, description=keep)
        return self.async_show_form(
            step_id=step,
            data_schema=vol.Schema(
                {
                    url_key: str,
                    token_key: TOKEN_FIELD,
                    vol.Required(CONF_VERIFY_SSL, default=verify_ssl): BooleanSelector(),
                }
            ),
            errors=errors,
        )


class ChooseWhatIsSent(OptionsFlowWithReload):
    """Names for proxies and devices, and leave out proxies, devices or weak signals."""

    _names_locked = False

    async def _lock_names(self) -> bool:
        """Grey out the names switch if BlueWatch can't use it. Never while it is on."""
        entry = self.config_entry
        if entry.options.get(CONF_DEVICE_NAMES) or entry.state is not ConfigEntryState.LOADED:
            return False
        return not await entry.runtime_data.ask()

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The only screen."""
        errors: dict[str, str] = {}
        if user_input is not None:
            typed = [a.strip().upper().replace("-", ":") for a in user_input.get(CONF_SKIP_DEVICES, [])]
            devices = sorted({a for a in typed if a})
            if all(_ADDRESS.fullmatch(a) for a in devices):
                options: dict[str, Any] = {
                    CONF_SKIP_PROXIES: user_input.get(CONF_SKIP_PROXIES, []),
                    CONF_SKIP_DEVICES: devices,
                    CONF_ROOM_NAMES: user_input.get(CONF_ROOM_NAMES, False),
                    CONF_DEVICE_NAMES: user_input.get(CONF_DEVICE_NAMES, False),
                }
                if user_input.get(CONF_MIN_RSSI) is not None:
                    options[CONF_MIN_RSSI] = int(user_input[CONF_MIN_RSSI])
                if self.config_entry.options.get(CONF_PAUSED):
                    options[CONF_PAUSED] = True  # only the switch may resume sending
                return self.async_create_entry(data=options)
            errors[CONF_SKIP_DEVICES] = "invalid_address"
        if user_input is None:
            self._names_locked = await self._lock_names()
        current = self.config_entry.options if user_input is None else user_input

        names = listener_names(
            with_offline(bluetooth.async_current_scanners(self.hass), proxy_names(self.hass))
        )
        # Even a proxy that was removed must not lose its place in the list.
        for source in self.config_entry.options.get(CONF_SKIP_PROXIES, []):
            names.setdefault(source, source)
        proxies = [
            SelectOptionDict(value=source, label=name)
            for source, name in sorted(names.items(), key=lambda item: item[1])
        ]
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ROOM_NAMES, default=current.get(CONF_ROOM_NAMES, False)
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_DEVICE_NAMES, default=current.get(CONF_DEVICE_NAMES, False)
                    ): BooleanSelector(BooleanSelectorConfig(read_only=self._names_locked)),
                    vol.Optional(
                        CONF_SKIP_PROXIES, default=list(current.get(CONF_SKIP_PROXIES, []))
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=proxies, multiple=True, mode=SelectSelectorMode.LIST
                        )
                    ),
                    vol.Optional(
                        CONF_SKIP_DEVICES, default=list(current.get(CONF_SKIP_DEVICES, []))
                    ): TextSelector(TextSelectorConfig(multiple=True)),
                    vol.Optional(
                        CONF_MIN_RSSI,
                        description={"suggested_value": current.get(CONF_MIN_RSSI)},
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=-120, max=-20, step=1, unit_of_measurement="dBm",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                }
            ),
            errors=errors,
        )
