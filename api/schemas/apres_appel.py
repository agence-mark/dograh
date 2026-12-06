"""[.mark] The after-call settings (chantier l-agent-travaille, L4, A1 to A10).

Two levels (A6):

- ``ReglagesApresAppel``: the ORGANIZATION's settings, ``organization_configurations``
  key ``APRES_APPEL`` (no migration): the summary model and its key, the mail server,
  the recap hours, and each module's settings (custom webhook; SMS and connectors
  arrive with L5 and L6).
- ``ApresAppelAgent``: what an AGENT switches on (``workflow_configurations.apres_appel``).
  ⛔ Off by default (X2): an agent that switches nothing on is not touched; the
  after-call of before (webhooks, QA) runs as it did.

Passwords and secrets are never stored here: a reference ``mark-cle:<uuid>`` to the
« Keys » library (A4 SMTP password, A7 webhook secret, A3 summary key).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from api.services.cles_reference import est_reference

_ADRESSE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
MODULES_CONNUS = ("webhook", "connecteurs", "sms")

# The names of the steps, in their order on screen (A9).
ETAPES = ("ecriture", "synthese", "mail")

MODELE_SYNTHESE_DEFAUT = "mistral-small-latest"


def verifier_adresses(valeurs: list[str]) -> list[str]:
    """Trimmed, de-duplicated, each a plausible mail address (refused otherwise)."""
    propres: list[str] = []
    for brute in valeurs or []:
        adresse = (brute or "").strip()
        if not adresse:
            continue
        if len(adresse) > 254 or not _ADRESSE.match(adresse):
            raise ValueError(f"« {adresse} » is not a mail address.")
        if adresse.lower() not in {a.lower() for a in propres}:
            propres.append(adresse)
    if len(propres) > 20:
        raise ValueError("At most 20 addresses.")
    return propres


def _reference_ou_vide(valeur: str | None) -> str | None:
    if valeur is None or not str(valeur).strip():
        return None
    if not est_reference(valeur):
        raise ValueError("Choose the key in the « Keys » library (never typed here).")
    return valeur


class ReglagesSynthese(BaseModel):
    modele: str = Field(
        default=MODELE_SYNTHESE_DEFAUT,
        min_length=1,
        max_length=100,
        description="Mistral model of the summary (A3): a smaller one than the agent's, its own rate limit.",
    )
    cle: str | None = Field(
        default=None,
        description="The client's Mistral key, a reference to the « Keys » library.",
    )
    nom_assistant: str | None = Field(
        default=None,
        max_length=60,
        description="How the summary names the voice assistant. Empty: « the voice assistant ».",
    )
    nom_entreprise: str | None = Field(
        default=None,
        max_length=120,
        description="The company the assistant answers for. Empty: not named.",
    )
    consigne: str | None = Field(
        default=None,
        max_length=8000,
        description="The summary's instructions. Empty: the generic instructions written in the code.",
    )
    # Clôture, lot C (D18) : ce qui était une constante du code, réglable (avancé), valeurs d'avant par défaut.
    delai_s: float = Field(default=30.0, ge=5, le=120, description="[advanced] Seconds the summary model has to answer.")
    temperature: float = Field(default=0.2, ge=0, le=1, description="[advanced] Temperature of the summary model.")
    longueur_max: int = Field(default=400, ge=100, le=2000, description="[advanced] Longest summary, in tokens.")

    @field_validator("cle")
    @classmethod
    def _cle(cls, valeur: str | None) -> str | None:
        return _reference_ou_vide(valeur)


class ReglagesSmtp(BaseModel):
    """A generic mail server (Q1: the service is chosen at the Scaleway migration)."""

    hote: str | None = Field(default=None, max_length=200)
    port: int = Field(default=587, ge=1, le=65535)
    securite: Literal["starttls", "ssl", "aucune"] = "starttls"
    utilisateur: str | None = Field(default=None, max_length=200)
    mot_de_passe: str | None = Field(
        default=None, description="A reference to the « Keys » library."
    )
    expediteur: str | None = Field(default=None, max_length=254)
    nom_expediteur: str | None = Field(default=None, max_length=120)
    delai_s: int = Field(default=20, ge=5, le=120, description="[advanced] Seconds the mail server has to answer.")

    @field_validator("mot_de_passe")
    @classmethod
    def _mdp(cls, valeur: str | None) -> str | None:
        return _reference_ou_vide(valeur)

    @field_validator("expediteur")
    @classmethod
    def _expediteur(cls, valeur: str | None) -> str | None:
        if valeur is None or not valeur.strip():
            return None
        return verifier_adresses([valeur])[0]

    @property
    def configure(self) -> bool:
        return bool(self.hote and self.expediteur)


class ReglagesRecapitulatif(BaseModel):
    actif: bool = False
    heures: list[int] = Field(
        default_factory=lambda: [8],
        max_length=24,
        description="Hours of the day (0-23, the organization's timezone) the recap leaves.",
    )

    @field_validator("heures")
    @classmethod
    def _heures(cls, valeurs: list[int]) -> list[int]:
        for h in valeurs:
            if not 0 <= h <= 23:
                raise ValueError("An hour is between 0 and 23.")
        return sorted(set(valeurs))


class ReglagesWebhook(BaseModel):
    """A7: a custom n8n workflow after the call. The organization travels in the secret
    of the header, never as a field the model fills."""

    url: str | None = Field(default=None, max_length=2000)
    secret: str | None = Field(
        default=None, description="A reference to the « Keys » library."
    )
    delai_s: float = Field(default=10.0, ge=2, le=60, description="[advanced] Seconds the custom webhook has to answer.")

    @field_validator("secret")
    @classmethod
    def _secret(cls, valeur: str | None) -> str | None:
        return _reference_ou_vide(valeur)

    @field_validator("url")
    @classmethod
    def _url(cls, valeur: str | None) -> str | None:
        if valeur is None or not valeur.strip():
            return None
        valeur = valeur.strip()
        if not re.match(r"^https?://[^\s]+$", valeur):
            raise ValueError(
                "The address starts with https:// (or http:// on a local network)."
            )
        return valeur


class ReglagesReprises(BaseModel):
    """Clôture, lot C (D18) : les reprises de la chaîne d'après l'appel quand une étape échoue (avancé)."""

    tentatives_max: int = Field(default=3, ge=1, le=6, description="[advanced] Attempts of a step before giving up.")
    delai_1_s: int = Field(default=60, ge=10, le=3600, description="[advanced] Seconds before the 2nd attempt.")
    delai_2_s: int = Field(default=300, ge=10, le=3600, description="[advanced] Seconds before the 3rd attempt and the next ones.")


# Clôture, SA-3 (D18) : les issues d'un appel où personne n'a rien demandé (minuscules, comparées par inclusion) : pas de SMS.
ISSUES_SANS_SMS_PAR_DEFAUT = [
    "voicemail",
    "repondeur",
    "répondeur",
    "wrong_number",
    "faux_numero",
    "no_answer",
    "busy",
    "failed",
    "canceled",
    "cancelled",
    "machine",
]


class ReglagesApresAppel(BaseModel):
    format: Literal["apres-appel-mark"] = "apres-appel-mark"
    version: Literal[1] = 1
    synthese: ReglagesSynthese = Field(default_factory=ReglagesSynthese)
    smtp: ReglagesSmtp = Field(default_factory=ReglagesSmtp)
    recapitulatif: ReglagesRecapitulatif = Field(default_factory=ReglagesRecapitulatif)
    webhook: ReglagesWebhook = Field(default_factory=ReglagesWebhook)
    reprises: ReglagesReprises = Field(default_factory=ReglagesReprises)
    delai_sms_s: float = Field(default=15.0, ge=2, le=60, description="[advanced] Seconds the client's Twilio has to answer an SMS.")
    issues_sans_sms: list[str] = Field(
        default_factory=lambda: list(ISSUES_SANS_SMS_PAR_DEFAUT),
        max_length=40,
        description="[advanced] Call outcomes (lower case, matched by inclusion) after which no SMS goes out.",
    )

    @field_validator("issues_sans_sms")
    @classmethod
    def _issues(cls, valeurs: list[str]) -> list[str]:
        propres = [str(v).strip().lower() for v in valeurs if str(v).strip()]
        if any(len(v) > 40 for v in propres):
            raise ValueError("An outcome takes 40 characters at most.")
        return list(dict.fromkeys(propres))


# --------------------------------------------------------------------------- #
# What an agent switches on
# --------------------------------------------------------------------------- #

# The record's fields the after-call reads, by role. Default: a field of the same name.
ROLES_DE_LA_FICHE = (
    "nom",
    "prenom",
    "mail",
    "motif",
    "degre_urgence",
    "type_demande",
    "numero_rappel",
)


# --------------------------------------------------------------------------- #
# The SMS of an agent (L6, plan sms-recapitulatif D1 to D11)
# --------------------------------------------------------------------------- #

LONGUEUR_SMS = 160
# A sender name Twilio accepts in France: 1 to 11 letters, digits or spaces, one letter at least.
_EXPEDITEUR = re.compile(r"^(?=.*[A-Za-z])[A-Za-z0-9 ]{1,11}$")
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def numero_e164(brut: str | None) -> str | None:
    """« 06 12 34 56 78 », « +33 6… », « 0033 6… » → « +33612345678 »; None when it is
    not a number. A national number without its country is read as French."""
    if not brut:
        return None
    chiffres = re.sub(r"[\s.\-()]", "", str(brut))
    if chiffres.startswith("00"):
        chiffres = "+" + chiffres[2:]
    elif re.fullmatch(r"0[1-9]\d{8}", chiffres):
        chiffres = "+33" + chiffres[1:]
    return chiffres if _E164.match(chiffres) else None


def est_un_mobile(e164: str | None) -> bool:
    """D4: a French mobile (06, 07). A foreign number is not taken (no SMS): telling a
    foreign mobile from a landline needs ``phonenumbers``, not in the image (R5)."""
    return bool(e164 and re.fullmatch(r"\+33[67]\d{8}", e164))


class SmsEnvoi(BaseModel):
    actif: bool = Field(
        default=False, description="Send this SMS after each call (off by default)."
    )
    texte: str | None = Field(
        default=None,
        max_length=480,
        description="The text with blanks ({{nom}}, {{motif}}…), filled by the record. Cut to 160 characters once filled.",
    )

    @model_validator(mode="after")
    def _texte_si_actif(self):
        self.texte = (self.texte or "").strip() or None
        if self.actif and not self.texte:
            raise ValueError("An SMS switched on needs its text.")
        return self


class SmsEquipe(SmsEnvoi):
    numeros: list[str] = Field(
        default_factory=list, max_length=5, description="The team's mobile numbers."
    )

    @field_validator("numeros")
    @classmethod
    def _numeros(cls, valeurs: list[str]) -> list[str]:
        propres = []
        for brut in valeurs:
            numero = numero_e164(brut)
            if numero is None:
                raise ValueError(f"« {brut} » is not a phone number.")
            if not est_un_mobile(numero):
                raise ValueError(f"« {brut} » is not a French mobile number (06, 07).")
            if numero not in propres:
                propres.append(numero)
        return propres

    @model_validator(mode="after")
    def _numeros_si_actif(self):
        if self.actif and not self.numeros:
            raise ValueError("The team SMS needs one number at least.")
        return self


class SmsAgent(BaseModel):
    """D1 to D11: sent by the client's Twilio after the call, never written by the model."""

    expediteur: str | None = Field(
        default=None,
        description="The sender name (« ENTREPRISE », 11 characters at most). Empty: the number of « Telephony ».",
    )
    appelant: SmsEnvoi = Field(default_factory=SmsEnvoi)
    equipe: SmsEquipe = Field(default_factory=SmsEquipe)

    @field_validator("expediteur")
    @classmethod
    def _expediteur(cls, valeur: str | None) -> str | None:
        valeur = (valeur or "").strip() or None
        if valeur and not _EXPEDITEUR.match(valeur):
            raise ValueError(
                "A sender name is 1 to 11 letters, digits or spaces, with one letter at least."
            )
        return valeur


class ApresAppelAgent(BaseModel):
    """What this agent's calls do after the call (A6). Off by default (X2)."""

    actif: bool = Field(
        default=False,
        description=(
            "Write each call in the client's database, then summarise it and mail the "
            "request, in the background after the call. Off: only a minimal line per call "
            "(time, duration, outcome, linked order), without transcript nor record; nothing is sent."
        ),
    )
    essais: bool = Field(
        default=False,
        description=(
            "Decision of Evan, 07/10: a test call (browser, keyboard, simulated series) writes "
            "nothing at the client's and sends nothing, unless this is on AND the after-call is on. "
            "Real calls are not concerned."
        ),
    )
    synthese: bool = Field(default=True, description="Summarise the call (A3).")
    mail: bool = Field(
        default=True, description="Mail each request to its recipients (A4)."
    )
    modules: list[str] = Field(
        default_factory=list,
        max_length=10,
        description="The organization's modules this agent uses (custom webhook…).",
    )
    champs: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Which field of the record holds each role (name, first name, mail, reason, "
            "urgency, request type, call-back number). Empty: the field of the same name."
        ),
    )

    sms: SmsAgent = Field(
        default_factory=SmsAgent, description="The SMS of the module « sms » (L6)."
    )

    @field_validator("modules")
    @classmethod
    def _modules(cls, valeurs: list[str]) -> list[str]:
        propres = []
        for nom in valeurs:
            if nom not in MODULES_CONNUS:
                raise ValueError(f"Unknown module « {nom} ».")
            if nom not in propres:
                propres.append(nom)
        return propres

    @field_validator("champs")
    @classmethod
    def _champs(cls, valeurs: dict[str, str]) -> dict[str, str]:
        propres = {}
        for role, champ in (valeurs or {}).items():
            if role not in ROLES_DE_LA_FICHE:
                raise ValueError(f"Unknown role « {role} ».")
            champ = (champ or "").strip()
            if champ and champ != role:
                if not re.match(r"^[A-Za-z][A-Za-z0-9_]{0,63}$", champ):
                    raise ValueError(f"« {champ} » is not a field name.")
                propres[role] = champ
        return propres

    def champ(self, role: str) -> str:
        return self.champs.get(role) or role


# --------------------------------------------------------------------------- #
# The section « After the call » of the run window (A9)
# --------------------------------------------------------------------------- #

StatutEtape = Literal["en_attente", "en_cours", "ok", "echec", "ignoree"]


class EtapeApresAppel(BaseModel):
    nom: str
    statut: StatutEtape
    tentatives: int = 0
    definitive: bool = False
    detail: str | None = None
    le: datetime | None = None
    envois: list[dict] = Field(default_factory=list)


class MentionDuRun(BaseModel):
    """l-agent-collegue, L8: a person of the team concerned by this call (``mark.mention``)."""

    personne: str = Field(description="First and last name, as the client wrote them (else the key).")
    source: str = Field(description="transfert, transmission, destinataire, rendez_vous, nom_cite")
    certitude: str = Field(description="certaine, detectee, a_confirmer")
    extrait: str | None = None


class ActionEquipe(BaseModel):
    """l-agent-collegue, L8: what the agent did for the team during the call, read in the record."""

    type: str = Field(
        description="transfert, transmission, rappel, rendez_vous, verification, dossier_lu"
    )
    personne: str | None = None
    detail: str | None = None
    le: datetime | None = None


class ApresAppelDuRun(BaseModel):
    actif: bool = Field(
        description="False: this run's agent does not use the after-call."
    )
    essai: bool = Field(
        default=False,
        description="A test call kept out of the after-call (decision of Evan, 07/10).",
    )
    etapes: list[EtapeApresAppel] = Field(default_factory=list)
    appel_id: int | None = None
    demande_id: int | None = None
    synthese: str | None = None
    autre_demande_ouverte_id: int | None = None
    # l-agent-collegue, L8: the sub-part « Mentions » of the section, and the record's verdict (L7, Q-2).
    mentions: list[MentionDuRun] = Field(default_factory=list)
    mentions_illisibles: bool = Field(
        default=False, description="The client's database could not be read for the mentions."
    )
    actions_equipe: list[ActionEquipe] = Field(default_factory=list)
    qualite_fiche: dict | None = Field(
        default=None,
        description="The record's verdict: statut (complete, a_reprendre, non_controle) and problemes.",
    )


class AdressesNotification(BaseModel):
    """A5, PN6: the organization's addresses (only its own calls) and the .mark ones of
    the installation (everything, read-only on screen)."""

    organisation: list[str] = Field(default_factory=list)
    installation: list[str] = Field(default_factory=list)


class ReglagesInstallation(BaseModel):
    """Decision of Evan, 07/10 (n° 319, option A): the installation's settings, kept in
    .mark's organization and changed by superusers only. The addresses receive every
    organization's alerts; the mail server sends them for an organization without its
    own (its password: a key of .mark's « Keys »)."""

    adresses_notification: list[str] = Field(default_factory=list)
    smtp: ReglagesSmtp = Field(default_factory=ReglagesSmtp)

    @field_validator("adresses_notification")
    @classmethod
    def _adresses(cls, valeurs: list[str]) -> list[str]:
        return verifier_adresses(valeurs)


class EcranInstallation(BaseModel):
    """What a superuser sees: the settings, which organization holds them (its id), and
    whether it is the one selected."""

    reglages: ReglagesInstallation
    organisation_mark: int | None = None
    ici: bool = False


class EssaiMail(BaseModel):
    destinataire: str

    @model_validator(mode="after")
    def _adresse(self):
        self.destinataire = verifier_adresses([self.destinataire])[0]
        return self
