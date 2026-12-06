"""[.mark] Correctifs D2-31 : le texte de l'accueil se compose d'après les étapes installées ; les tests de cohérence des phrases lisent le texte rendu avec TOUTES les missions
(celui d'avant le correctif), jamais le gabarit brut dont les lignes d'étape sont des trous."""

from __future__ import annotations

from api.services.gabarits import formulaire as F
from api.services.gabarits import gabarit as G
from api.services.gabarits import styles as ST
from api.services.gabarits import trous as T

TOUTES_LES_MISSIONS = ["prise_de_commande", "prise_de_reservation", "suivi_reclamation_message", "renseignements"]


def texte_complet(nom: str, missions: list[str] | None = None) -> str:
    """Le texte du gabarit ``nom`` rendu pour un restaurant qui a ``missions`` (toutes par défaut) ; les variables d'appel restent telles."""
    g = G.charger()
    f = F.completer({"nom_etablissement": "Chez Neuf", "missions": missions or TOUTES_LES_MISSIONS, "style": "chaleureux", "prenom_assistante": "Léa",
                     "type_d_etablissement": "pizzeria", "adresse": {"commune": "Senlis"}, "services": ["emporter"]})
    return T.remplir(g.textes[nom].strip(), T.valeurs_des_trous(g.trous, f, ST.textes()), trous=set(g.trous))
