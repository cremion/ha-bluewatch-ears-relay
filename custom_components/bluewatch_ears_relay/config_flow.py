"""Setup screens for BlueWatch Ears Relay."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_TOKEN, CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    EarAuthError,
    EarClient,
    EarError,
    EarNotBlueWatchError,
    EarPausedError,
    normalize_url,
)
from .const import DOMAIN

TOKEN_FIELD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class BlueWatchEarsRelayFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the BlueWatch address and the ear token."""

    VERSION = 1

    async def _check(
        self, url: str, token: str
    ) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
        """Returns (errors, entry data, BlueWatch's answer)."""
        try:
            url = normalize_url(url)
        except ValueError:
            return {CONF_URL: "invalid_url"}, {}, {}
        token = token.strip()
        if not (token.isascii() and token.isprintable()) or " " in token:
            return {CONF_TOKEN: "invalid_auth"}, {}, {}
        client = EarClient(async_get_clientsession(self.hass), url, token)
        try:
            info = await client.hello()
        except EarAuthError:
            return {CONF_TOKEN: "invalid_auth"}, {}, {}
        except EarPausedError:
            return {"base": "paused"}, {}, {}
        except EarNotBlueWatchError:
            return {CONF_URL: "not_bluewatch"}, {}, {}
        except EarError:
            return {CONF_URL: "cannot_connect"}, {}, {}
        return {}, {CONF_URL: url, CONF_TOKEN: token}, info

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """First setup."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, data, info = await self._check(user_input[CONF_URL], user_input[CONF_TOKEN])
            if not errors:
                await self.async_set_unique_id(f"{data[CONF_URL]}#{info['ear']['id']}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"BlueWatch ear: {info['ear'].get('name', 'Home Assistant')}", data=data
                )
        return self._form("user", (user_input or {}).get(CONF_URL), errors)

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
        if user_input is not None:
            errors, data, info = await self._check(user_input[CONF_URL], user_input[CONF_TOKEN])
            if not errors:
                unique_id = f"{data[CONF_URL]}#{info['ear']['id']}"
                other = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id)
                if other and other.entry_id != entry.entry_id:
                    return self.async_abort(reason="already_configured")
                return self.async_update_reload_and_abort(entry, unique_id=unique_id, data=data)
        return self._form(step, (user_input or entry.data).get(CONF_URL), errors)

    def _form(self, step: str, url: str | None, errors: dict[str, str]) -> ConfigFlowResult:
        url_key = vol.Required(CONF_URL, default=url) if url else vol.Required(CONF_URL)
        return self.async_show_form(
            step_id=step,
            data_schema=vol.Schema({url_key: str, vol.Required(CONF_TOKEN): TOKEN_FIELD}),
            errors=errors,
        )
