"""[.mark] Lot 4, L4-9 (fiche « temps d'attente et conseil », lot C-2, exigence C17, piège 4) : l'écart de contrat ``M2-conseil`` (la case ``conseil`` de ``lire``).

La case est ajoutée à la fin de ``cases_ajoutees`` de ``ecarts_v7.json`` ; ``7.json`` est régénéré par le geste unique de ``ordre-des-lots.md`` ; ``6.json`` ne bouge pas
d'un octet (un agent déjà publié n'est jamais touché) ; la description tient en 39 caractères pour que la commande reste sous son plafond (piège 31 : 12 484 sur 12 501).

| N° | Exigence | Test |
|---|---|---|
| C17 | la case ``conseil`` est dans ``lire`` de ``7.json``, après ``la_liste`` ; ``6.json`` identique à l'octet (empreinte du contenu en LF) | ``test_case_dans_le_contrat`` |
| C17 | la commande (``vide``) vaut 12 484 au plus et la case y est | ``test_budget_de_vide`` |
| C17 | ``7.json`` est ce que le geste unique en tire : rien d'écrit à la main | ``test_7_json_est_la_derivation`` |
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from api.services.commande.contrat import LISTES
from api.services.gabarits.restauration.textes import banc

CONTRATS = Path(banc.__file__).parent / "gemma-4" / "contrats"
EMPREINTE_DE_6 = "6c6e1c47b5cbe24b66a27ae7783517d82abe18387544ee6300dd26c34f80d324"  # contenu en LF (piège 15 : jamais l'octet d'un fichier Windows)


def _lire_de(version: str) -> dict:
    contrat = json.loads((CONTRATS / f"{version}.json").read_text(encoding="utf-8"))
    return next(o["function"]["parameters"]["properties"] for o in contrat["etapes"]["commande"]["outils"] if o["function"]["name"] == "lire")


def test_case_dans_le_contrat():
    cases = list(_lire_de("7"))
    assert "conseil" in cases and cases.index("conseil") > cases.index("la_liste"), cases
    assert _lire_de("7")["conseil"]["type"] == "boolean"
    assert "conseil" not in _lire_de("6")  # la v6 n'a pas la case
    contenu = (CONTRATS / "6.json").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(contenu).hexdigest() == EMPREINTE_DE_6


def test_budget_de_vide():
    commande = next((systeme, outils) for etape, systeme, outils in banc.requetes_types("gemma-4") if etape == "commande")
    assert '"conseil"' in commande[1]
    assert len(commande[0]) + len(commande[1]) <= 12484, len(commande[0]) + len(commande[1])


def test_7_json_est_la_derivation():
    attendu = json.dumps(banc.derivation_du_contrat(banc.rendus(), {"commande": set(LISTES)}), ensure_ascii=False, indent=1) + "\n"
    assert (CONTRATS / "7.json").read_bytes().decode("utf-8").replace("\r\n", "\n") == attendu
