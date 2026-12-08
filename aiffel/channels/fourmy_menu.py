"""Commande ``/fourmy`` : état du raccordement à Fourmy et lien pour changer la clé (exploitant).

Traitée hors modèle. La clé ne se saisit jamais dans la conversation : un lien à usage unique
ouvre la page ``/fourmy``. La clé doit ouvrir la même ferme Fourmy (``FourmyService.connect``).
"""

from __future__ import annotations

from dataclasses import dataclass

from aiffel.channels.base import Button, OutboundMessage
from aiffel.channels.dispatcher import Caller
from aiffel.farm_context import FarmRef
from aiffel.fourmy import FourmyService
from aiffel.pairing import PURPOSE_FOURMY, PairingService

OWNER_ONLY = "Seul l'exploitant de la ferme gère la clé Fourmy. /aide"
INTRO = (
    "Fourmy tient la gestion de la ferme (parcelles, interventions, stocks). Une fois relié, je "
    "réponds à vos questions et à celles de vos salariés.\n"
    "Dans Fourmy : Ma ferme, puis Accès externes, puis Créer une clé. Ouvrez au moins le "
    "Parcellaire en lecture, puis enregistrez la clé ici."
)


@dataclass
class FourmyMenu:
    pairing: PairingService
    fourmy: FourmyService
    public_base_url: str

    async def command(self, caller: Caller, farm: FarmRef) -> list[OutboundMessage]:
        if farm.role != "owner":
            return [OutboundMessage(text=OWNER_ONLY)]
        status = await self.fourmy.status(farm.farm_id)
        if status is None or status.status == "revoked":
            return await self.link(caller, INTRO, "Relier Fourmy")
        if status.status == "needs_reconnect":
            text = (
                "🔑 Fourmy a refusé la clé de la ferme (révoquée ou expirée). Créez-en une "
                "nouvelle dans Fourmy (Ma ferme, puis Accès externes), puis enregistrez-la."
            )
            return await self.link(caller, text, "Enregistrer une nouvelle clé")
        text = (
            f"✅ Ferme reliée à Fourmy ({status.base_url}).\n"
            f"{len(status.tools)} outil(s) de lecture ouverts par la clé.\n"
            "Pour changer de clé (modules ouverts, clé renouvelée), utilisez le lien ci-dessous."
        )
        return await self.link(caller, text, "Changer de clé")

    async def link(self, caller: Caller, text: str, label: str) -> list[OutboundMessage]:
        code = await self.pairing.create_code(caller.identity_id, PURPOSE_FOURMY)
        url = f"{self.public_base_url.rstrip('/')}/fourmy?c={code}"
        minutes = int(self.pairing.ttl.total_seconds() // 60)
        note = (
            f"La clé se saisit sur une page web (lien valable {minutes} minutes, une seule fois)."
        )
        if url.startswith("https://"):
            return [
                OutboundMessage(text=f"{text}\n\n{note}", buttons=[[Button(label=label, url=url)]])
            ]
        return [OutboundMessage(text=f"{text}\n\n{note}\n{url}")]
