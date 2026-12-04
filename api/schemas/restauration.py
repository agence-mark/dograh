"""[.mark] Module Restauration, lot 6 : les corps et les réponses des routes du temps (contrat portail ↔ fork § 2, figé dans ``contrat_portail_fork.json``).

La puce du temps du portail lit l'état de chaque type de commande et ce que l'agent annonce (``GET``), et pose le chiffre d'un type ou d'une zone
de livraison et la pause d'un type (``PUT``, TA-13 : le bouton ; V-5 : plus de durée ajoutée). Aucun texte de caisse : des valeurs fermées et des nombres.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TypeDeCommande = Literal["emporter", "livraison", "sur_place", "reservation"]


class PauseDemandee(BaseModel):
    """Une pause du type. Sans ``jusqu_a`` ni ``minutes`` : jusqu'à la fin de la journée (une pause oubliée ne dure jamais plus d'un jour)."""

    model_config = ConfigDict(extra="forbid")

    jusqu_a: datetime | None = Field(default=None, description="Reprise à cette heure (avec fuseau).")
    minutes: int | None = Field(default=None, ge=1, le=720, description="Reprise dans ce nombre de minutes.")


class TempsDemande(BaseModel):
    """Le bouton (TA-13, D2 d'Evan) : ``minutes`` est LE CHIFFRE annoncé, du type (emporter, sur place) ou de la zone ``zone_id`` (livraison) ; un clic de
    l'écran = ± 5, envoyé comme le nouveau chiffre. Absent : pas touché. ``pause`` absente laisse la pause intacte, ``null`` la lève (jamais avec une zone :
    la pause est celle du type)."""

    model_config = ConfigDict(extra="forbid")

    type: TypeDeCommande
    minutes: int | None = Field(
        default=None, ge=5, le=240, multiple_of=5, description="Le chiffre annoncé, en minutes (5 à 240, pas de 5) : ce que l'agent dit. Absent : pas touché.")
    zone_id: int | None = Field(default=None, description="Livraison : la zone dont on règle le chiffre (une zone de CET établissement, 404 sinon).")
    pause: PauseDemandee | None = Field(default=None, description="Absente : pas touchée. null : levée. Objet : en pause.")

    @model_validator(mode="after")
    def _pas_de_null_pour_le_chiffre(self):
        """F58 (clôture lot 3) : un champ absent ne change rien ; un ``null`` explicite n'a pas de sens pour le chiffre ni la zone (seule la pause se lève
        par ``null``) : 422 qui nomme le champ."""
        nuls = sorted(n for n in ("minutes", "zone_id") if n in self.model_fields_set and getattr(self, n) is None)
        if nuls:
            raise ValueError(f"null is not allowed for: {', '.join(nuls)}")
        return self


class AnnonceRendue(BaseModel):
    format: Literal["heure_fixe", "tranche", "duree"]
    minutes: int = Field(description="La durée annoncée à partir de maintenant, entière, arrondie vers le haut.")
    prete: datetime
    debut: datetime | None = None
    fin: datetime | None = None
    phrase: str = Field(description="L'annonce en français : « dans 30 minutes », « à 20 h 15 », « entre 20 h 15 et 20 h 30 ».")


class ZoneRendue(BaseModel):
    zone_id: int
    nom: str
    delai_zone: int | None = Field(default=None, description="Le délai de la zone, EN ENTIER, en minutes ; ``None`` : non renseigné (jamais 0).")
    annonce: AnnonceRendue | None = Field(default=None, description="Ce que l'agent annoncerait ; ``None`` quand la zone n'a pas de délai (TA-8).")


class TypeRendu(BaseModel):
    type: TypeDeCommande
    ouvert: bool
    raison: str | None = Field(default=None, description="Pourquoi fermé (liste fermée du classeur), vide quand ouvert.")
    reprise: datetime | None = None
    pause_jusqu_a: datetime | None = None
    chiffre: int | None = Field(
        default=None, description="Le chiffre du bouton de ce type (``delai_annonce``), celui que le bouton change ; ``None`` : non renseigné (jamais 0).")
    chiffre_de_la_caisse: bool = Field(
        default=False, description="Le chiffre de ce type vient de la caisse (état lu dans la caisse, temps de préparation porté) : le bouton est en lecture seule.")
    format: Literal["heure_fixe", "tranche", "duree"]
    delai_minutes: int | None = Field(
        default=None, description="Le délai annoncé du type (le chiffre, ou le temps de la caisse) ; ``None`` sans chiffre (jamais 0), pour la livraison (portée par chaque zone) et la réservation.")
    annonce: AnnonceRendue | None = None
    par_zone: list[ZoneRendue] = Field(default_factory=list, description="Livraison seulement : ce que l'agent annoncerait maintenant, par zone.")


class EtatDeLaCaisse(BaseModel):
    mode: Literal["normal", "deborde", "pause"]
    minutes_en_plus: int
    reprise: datetime | None = None
    temps_preparation: int | None = None


class TempsRendu(BaseModel):
    """L'état combiné par type et ce que l'agent annonce. ``lecture_seule`` : la caisse porte l'état, la puce l'affiche sans le modifier (E-49)."""

    types: list[TypeRendu]
    source_de_l_etat: Literal["caisse", "portail"]
    lecture_seule: bool
    etat_caisse: EtatDeLaCaisse | None = None
    moment: datetime
