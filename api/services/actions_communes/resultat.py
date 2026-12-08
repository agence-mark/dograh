"""[.mark] Le retour fermé d'un geste d'une action interne (commande, réservation, service) : le même que celui du classeur (``Resultat(statut, faits, suggestion, manque)``).

Seul point de contact du mécanisme commun avec la couche d'accès : le reste du paquet importe d'ici, jamais du classeur.
"""

from api.db.bases_clients.restauration_commun import STATUTS, Resultat
from api.services.mots_dits import numero_en_lettres

__all__ = [
    "STATUTS", "Resultat", "avec_le_fait_du_numero_affiche", "avec_numero_affiche", "avec_numeros_retenus", "numero_est_dit",
]

CLE_NUMERO_RETENU = "numero_retenu_dit"
CLE_SECOND_NUMERO_RETENU = "second_numero_retenu_dit"
# M98 : le numéro d'où la personne appelle, gardé : porté dans les FAITS (en lettres, par paires) pour que l'agent puisse le dire si on le lui
# demande, jamais ajouté à la phrase dite.
CLE_NUMERO_AFFICHE = "numero_affiche_dit"
# M110 (appel 2593) : un numéro s'affiche pour cet appel : le modèle le SAIT dès le premier geste (commande, réservation) et ne le demande pas.
# Un booléen, jamais le numéro (il n'est dit qu'à la demande, par ``numero_affiche_dit``).
CLE_NUMERO_S_AFFICHE = "numero_s_affiche"
# Ces statuts finaux portent déjà leur propre confirmation : on n'y ajoute pas le numéro qui s'affiche (M98).
_STATUTS_FINAUX = ("ENREGISTREE", "DEJA_FAIT", "TRANSMISE")
# C6 n° 10 : ce qui était déjà fait ou transmis ne porte pas de numéro retenu ; un enregistrement le porte (Gemma le dit, le code vérifie le chiffre).
_STATUTS_SANS_NUMERO = ("DEJA_FAIT", "TRANSMISE")


def avec_numeros_retenus(r: Resultat, numero: str | None = None, second: str | None = None) -> Resultat:
    """Mécanisme commun : un numéro DICTÉ et retenu dans cet appel du geste est porté dans les faits, tel que retenu (``numero_retenu_dit``, en lettres par paires) : jamais relu de
    mémoire par le modèle, qui peut avoir gardé l'ancien après une correction. C6 n° 10 (décision d'Evan 25/11 9 h 30) : aucune phrase n'est composée ici ; Gemma dit le numéro d'après ce fait, le code vérifie le chiffre. ``numero``/``second`` : E.164 retenus, ``None`` s'il n'y a rien à dire (numéro qui s'affiche, déjà dit,
    refusé). Rien pour une commande déjà faite ou transmise ; un enregistrement le porte (la confirmation et le numéro sont dits par le modèle). Aucun mot de métier."""
    if r.statut in _STATUTS_SANS_NUMERO or not (numero or second):
        return r
    faits = dict(r.faits)
    if numero:
        faits[CLE_NUMERO_RETENU] = numero_en_lettres(numero)
    if second:
        faits[CLE_SECOND_NUMERO_RETENU] = numero_en_lettres(second)
    return Resultat(r.statut, faits, r.suggestion, r.manque)


def avec_le_fait_du_numero_affiche(retour: dict, affiche: str | None) -> dict:
    """M110 : le retour d'un geste porte ``numero_s_affiche: true`` quand un numéro s'affiche pour l'appel ; rien sinon. Aucun mot de métier."""
    if affiche and isinstance(retour.get("faits"), dict):
        retour["faits"] = {**retour["faits"], CLE_NUMERO_S_AFFICHE: True}
    return retour


def numero_est_dit(r_faits: dict) -> bool:
    """Ce résultat porte un numéro retenu, que Gemma dit d'après les faits."""
    return CLE_NUMERO_RETENU in r_faits or CLE_SECOND_NUMERO_RETENU in r_faits


def avec_numero_affiche(r: Resultat, affiche: str | None) -> Resultat:
    """M98 : le numéro qui s'affiche, gardé pour ce geste, est porté dans les faits (``numero_affiche_dit``, par paires), sans toucher à la
    phrase. Rien pour un statut final ni sans numéro. Aucun mot de métier."""
    if r.statut in _STATUTS_FINAUX or not affiche:
        return r
    return Resultat(r.statut, {**r.faits, CLE_NUMERO_AFFICHE: numero_en_lettres(affiche)}, r.suggestion, r.manque)
