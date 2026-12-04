"""[.mark] Chantier Partie 1, lot 17 : le formulaire du restaurateur écrit dans la base du client (couche d'accès, une transaction).

Rejouable sans effet double (D10, installation reprenable) : l'établissement est retrouvé par sa clé, les créneaux et la durée
d'une table sont remplacés par ceux du formulaire ; les horaires et les zones déjà posés ne le sont JAMAIS (lot 19 bis : réglés au portail, ils survivent à une réinstallation ; seule une zone neuve entre), les réglages par type sont posés par ``INSERT ... ON CONFLICT``. Seul ce que le formulaire DIT est écrit : une donnée absente
(niveau B ou C laissé vide) ne remplace rien de ce qui existe. La carte passe par ``importer_carte`` (idempotent, n'écrase jamais une ligne
qu'une personne a écrite).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import asyncpg

from api.db.bases_clients.horaires_caisse import horaires_du_classeur
from api.db.bases_clients.restauration_carte import importer_carte
from api.db.bases_clients.restauration_commun import maintenant, poser_session
from api.db.bases_clients.restauration_temps import chiffre_saisi, poser_le_chiffre

JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
TYPES_DES_SERVICES = ("emporter", "livraison", "sur_place")


def horaires_en_texte(horaires: Mapping[str, Any]) -> str:
    """``{"1": [["11:00", "14:00"], ["18:00", "22:30"]]}`` -> « lundi : 11:00-14:00 et 18:00-22:30 » ; les SEPT jours sont écrits, un jour sans plage
    est « dimanche : fermé » (lot 19 bis, S10 : le lecteur des horaires, ``etat_ouverture.vers_expression_osm``, exige une ligne par jour)."""
    lignes = []
    for i, jour in enumerate(JOURS, 1):
        plages = horaires.get(str(i)) or []
        lignes.append(f"{jour} : " + (" et ".join(f"{a}-{b}" for a, b in plages) if plages else "fermé"))
    return "\n".join(lignes)


async def _entreprise(connexion: asyncpg.Connection, nom: str) -> int:
    existante = await connexion.fetchval("SELECT id FROM mark.entreprise ORDER BY id LIMIT 1")
    if existante is not None:
        return existante
    return await connexion.fetchval("INSERT INTO mark.entreprise (raison_sociale) VALUES ($1) RETURNING id", nom)


def _numero_de_transfert_ecrit(f: Mapping[str, Any]) -> str | None:
    """D2-28 : le numéro écrit est celui du schéma de l'établissement (normalisé) ; un numéro invalide n'est jamais écrit (la saisie l'a déjà refusé)."""
    from api.services.gabarits.formulaire import numero_de_transfert

    try:
        return numero_de_transfert((f.get("transfert") or {}).get("numero"))
    except ValueError:
        return None


async def _ecrire_le_site(connexion: asyncpg.Connection, cle: str, f: Mapping[str, Any]) -> int:
    """L'établissement (adresse, horaires, transfert) : créé ou mis à jour ; ses horaires ne sont jamais remplacés s'il en a déjà."""
    adresse = f.get("adresse") or {}
    horaires = f.get("horaires") if isinstance(f.get("horaires"), Mapping) else None
    site = await connexion.fetchval(
        """
        INSERT INTO mark.site (entreprise_id, cle, nom, actif, fuseau, adresse, adresse_voie, adresse_cp, adresse_insee, adresse_commune,
                               horaires_texte, numero_transfert)
        VALUES ($1, $2, $3, true, 'Europe/Paris', $4, $5, $6, $7, $8, $9, $10)
        ON CONFLICT (cle) DO UPDATE SET
            nom = EXCLUDED.nom, actif = true, adresse = EXCLUDED.adresse, adresse_voie = EXCLUDED.adresse_voie, adresse_cp = EXCLUDED.adresse_cp,
            adresse_insee = EXCLUDED.adresse_insee, adresse_commune = EXCLUDED.adresse_commune,
            horaires_texte = coalesce(mark.site.horaires_texte, EXCLUDED.horaires_texte),
            numero_transfert = coalesce(EXCLUDED.numero_transfert, mark.site.numero_transfert)
        RETURNING id
        """,
        await _entreprise(connexion, f["nom_etablissement"]), cle, f["nom_etablissement"],
        ", ".join(x for x in (adresse.get("voie"), f"{adresse.get('code_postal') or ''} {adresse.get('commune') or ''}".strip()) if x),
        adresse.get("voie"), adresse.get("code_postal"), adresse.get("insee"), adresse.get("commune"),
        horaires_en_texte(horaires) if horaires else None, _numero_de_transfert_ecrit(f),
    )
    # Lot 19 bis (K-reinst) : rejouer l'installation ne remplace JAMAIS des horaires déjà posés (par le premier passage ou réglés au portail) : seul un établissement sans horaires reçoit ceux du formulaire.
    if horaires and not await connexion.fetchval("SELECT 1 FROM mark.horaire WHERE site_id = $1 LIMIT 1", site):
        for jour, plages in horaires.items():
            for ouverture, fermeture in plages or []:
                await connexion.execute(
                    "INSERT INTO mark.horaire (site_id, jour, ouverture, fermeture) VALUES ($1, $2, $3::text::time, $4::text::time)",
                    site, int(jour), ouverture, fermeture,
                )
    return site


async def _ecrire_les_services(connexion: asyncpg.Connection, site: int, f: Mapping[str, Any]) -> None:
    """Les réglages de l'établissement : moyens de paiement, allergènes, types de commande ouverts, préparation, commande pour plus tard, zones."""
    if f.get("moyens_paiement"):
        await connexion.execute("UPDATE mark.resto_reglage SET moyens_paiement = $2::text[] WHERE site_id = $1", site, list(f["moyens_paiement"]))
    if f.get("allergenes") in ("renseignes", "renvoyer_vers_le_restaurant"):
        await connexion.execute(
            "UPDATE mark.resto_reglage SET allergies_renvoyees_au_restaurant = $2 WHERE site_id = $1", site, f["allergenes"] == "renvoyer_vers_le_restaurant"
        )
    services = set(f.get("services") or ())
    preparation = f.get("temps_de_preparation") or {}
    for type_ in (*TYPES_DES_SERVICES, "reservation"):
        ouvert = (type_ in services) if type_ != "reservation" else ("prise_de_reservation" in (f.get("missions") or ()))
        await connexion.execute(
            "INSERT INTO mark.resto_reglage_type (site_id, type, ouvert) VALUES ($1, $2, $3) ON CONFLICT (site_id, type) DO UPDATE SET ouvert = EXCLUDED.ouvert",
            site, type_, ouvert,
        )
        if isinstance(preparation.get(type_), int):
            # Plan du lot 4 § 2 bis (coordinateur 04/12 14 h 30 ; P10, piège 38) : la même écriture que le bouton ; un 0 saisi est vide, hors bornes : ``ValueError``, rien d'écrit
            await poser_le_chiffre(connexion, site, type_, chiffre_saisi(preparation[type_]), await maintenant(connexion))
        plus_tard = (f.get("precommande") or {}).get(type_)
        if isinstance(plus_tard, Mapping):
            # Lot 19 (passe de mesure, conversation 7) : la commande pour plus tard, rubrique « precommande » du formulaire (C), jamais écrite avant :
            # Casa installée refusait « pour dix-neuf heures » (« Je ne prends pas de commande pour plus tard. »)
            await connexion.execute(
                "UPDATE mark.resto_reglage_type SET planifiee_permise = $3, jours_a_l_avance = $4, delai_minimal = $5 WHERE site_id = $1 AND type = $2",
                site, type_, bool(plus_tard.get("permise")), int(plus_tard.get("jours_a_l_avance") or 0), int(plus_tard.get("delai_minimal") or 0),
            )
    # 10B-f2 : une zone sans minimum n'est pas écrite (décision D3 : jamais mise en ligne sans son minimum) ; elle reste à compléter. (Depuis la 064 la colonne accepte l'inconnu : c'est la règle D3, plus la colonne, qui l'exige.)
    zones = [z for z in f.get("zones") or [] if isinstance(z, Mapping) and isinstance(z.get("minimum"), int) and str(z.get("nom") or "").strip()]
    if zones:
        for rang, z in enumerate(zones):
            forme = "rayon" if z.get("rayon_km") else "communes"
            valeurs = (z["nom"], forme, list(z.get("communes") or []), z.get("rayon_km"), z["minimum"], z.get("frais"), chiffre_saisi(z.get("delai")), z.get("gratuite_des"), rang)
            existante = await connexion.fetchval("SELECT id FROM mark.resto_zone WHERE site_id = $1 AND nom = $2", site, z["nom"])
            if existante is None:  # lot 19 bis (K-reinst) : une zone déjà là est gardée telle quelle (réglée au portail : minimum, frais, gratuité), jamais supprimée ; seule une zone neuve entre
                await connexion.execute(
                    "INSERT INTO mark.resto_zone (site_id, nom, forme, communes, rayon_km, minimum, frais, delai, gratuite_des, ordre, couleur) "
                    "VALUES ($1, $2, $3, $4::text[], $5, $6, $7, $8, $9, $10, $10 + 1)",  # frais ($7) restent NULL s'ils sont inconnus (DC-1), un 0 saisi reste 0 (gratuit) ; le délai ($8) suit la règle du bouton (5 à 240, pas de 5), un 0 saisi est vide (piège 38)
                    site, *valeurs,
                )


async def _ecrire_la_reservation(connexion: asyncpg.Connection, site: int, f: Mapping[str, Any]) -> None:
    """Les règles de réservation du formulaire : capacité, durée du repas, créneaux."""
    reservation = f.get("reservation") or {}
    if isinstance(reservation.get("capacite"), int):
        await connexion.execute(
            "INSERT INTO mark.resto_regle_reservation (site_id, couverts_simultanes) VALUES ($1, $2) "
            "ON CONFLICT (site_id) DO UPDATE SET couverts_simultanes = EXCLUDED.couverts_simultanes",
            site, reservation["capacite"],
        )
    if isinstance(reservation.get("duree_minutes"), int):
        await connexion.execute("DELETE FROM mark.resto_duree_groupe WHERE site_id = $1", site)
        await connexion.execute(
            "INSERT INTO mark.resto_duree_groupe (site_id, couverts_min, couverts_max, duree_minutes) VALUES ($1, 1, $2, $3)",
            site, max(1, int(reservation.get("capacite") or 1)), reservation["duree_minutes"],
        )
    if reservation.get("creneaux"):
        await connexion.execute("DELETE FROM mark.resto_service WHERE site_id = $1", site)
        for c in reservation["creneaux"]:
            await connexion.execute(
                "INSERT INTO mark.resto_service (site_id, nom, jours, debut, fin, pas_minutes) VALUES ($1, $2, $3::smallint[], $4::text::time, $5::text::time, $6)",
                site, c["nom"], list(c.get("jours") or range(1, 8)), c["debut"], c["fin"], int(c.get("pas_minutes") or 15),
            )


async def ecrire_le_formulaire(connexion: asyncpg.Connection, cle: str, f: Mapping[str, Any], auteur: str) -> dict[str, Any]:
    """Écrit ce que le formulaire dit pour l'établissement ``cle`` ; rend ``{etablissement_id, carte}``."""
    async with connexion.transaction():
        await poser_session(connexion, "mark", auteur)
        # D2-30 : la ligne de réglage d'un établissement qui n'existait pas est créée par le déclencheur de la 035 (module allumé) AVEC le défaut de la 027 : on retient
        # donc si l'établissement existait avant, pour écrire les moyens à sa création et jamais après.
        existait = await connexion.fetchval("SELECT 1 FROM mark.site WHERE cle = $1", cle) is not None
        site = await _ecrire_le_site(connexion, cle, f)
        # 10B-f2 (D2) : à la création de la ligne, les moyens de paiement sont ceux que le formulaire dit, sinon AUCUN (jamais « carte et espèces » par défaut de la base) ;
        # une ligne qui existe (réglée au portail, installation rejouée) n'est jamais touchée ici.
        await connexion.execute(
            "INSERT INTO mark.resto_reglage (site_id, moyens_paiement) VALUES ($1, $2::text[]) ON CONFLICT (site_id) DO "
            + ("NOTHING" if existait else "UPDATE SET moyens_paiement = EXCLUDED.moyens_paiement"),
            site, list(f.get("moyens_paiement") or []),
        )
        await _ecrire_les_services(connexion, site, f)
        await _ecrire_la_reservation(connexion, site, f)
    bilan = None
    carte = f.get("carte")
    if isinstance(carte, Mapping) and isinstance(carte.get("produits"), list):
        bilan = await importer_carte(connexion, site, json.loads(json.dumps(carte)), "import")
        await _poser_les_synonymes_du_formulaire(connexion, site, carte, auteur)
    return {"etablissement_id": site, "carte": bilan}


async def _poser_les_synonymes_du_formulaire(connexion: asyncpg.Connection, site: int, carte: Mapping[str, Any], auteur: str) -> None:
    """Lot 19 (passe de mesure : « reine » introuvable sur Casa installée par le formulaire) : les synonymes qu'une personne a écrits dans la carte
    du formulaire (``synonymes`` d'un produit ou d'une option) sont la surcouche de l'établissement, actifs tout de suite comme au portail ; ils
    ne passent pas par l'import de la caisse (une surcouche, jamais écrasée par une carte)."""
    from api.db.bases_clients.restauration_ecran import poser_les_synonymes

    lignes = [*(carte.get("produits") or []), *(o for g in carte.get("groupes") or [] if isinstance(g, Mapping) for o in g.get("options") or [])]
    for ligne in lignes:
        ref = (ligne.get("ref") or ligne.get("id")) if isinstance(ligne, Mapping) else None  # le format commun nomme la référence « id »
        if not ref:
            continue
        dits = [str(x).strip() for x in ligne.get("synonymes") or [] if str(x).strip()][:10]
        if dits:
            await poser_les_synonymes(connexion, site, str(ref), dits, auteur)


async def faits_de_l_etablissement(connexion: asyncpg.Connection, etablissement_id: int) -> dict[str, Any]:
    """Ce que la BASE porte pour l'établissement : chaque donnée B qu'elle peut dire présente ou absente (lot 19 bis, S7 : le formulaire figé à l'installation
    ne fait plus foi, ce qui est saisi à l'écran compte, ce qui est vidé manque). Ne disent rien (absents d'ici, le contrôle relit alors le formulaire) :
    les moyens de paiement et les allergènes (voir plus bas), dont la base porte une valeur par défaut qu'on ne distingue pas d'une saisie."""
    id_ = etablissement_id
    un = connexion.fetchval
    # Q-N10 (b), Pierre 04/12 22 h 58 : le chiffre (``delai_annonce``) est exigé pour l'emporter ET le sur place ouverts ; la livraison ne regarde que ses zones
    # (``zones.frais_et_delai``), son ``delai_annonce`` n'est plus lu (TA-14 : la zone porte le chiffre). Aucun de ces deux types ouvert : rien à exiger ici.
    types_au_chiffre_sans_chiffre = await un(
        "SELECT count(*) FROM mark.resto_reglage_type WHERE site_id = $1 AND ouvert AND type IN ('emporter', 'sur_place') AND delai_annonce IS NULL", id_)
    zones = await un("SELECT count(*) FROM mark.resto_zone WHERE site_id = $1", id_)
    faits = {
        "carte": bool(await un("SELECT count(*) FROM mark.resto_produit WHERE site_id = $1 AND NOT masque", id_)),
        "horaires": bool(await horaires_du_classeur(connexion, id_)),  # 10B-f2 (D2) : ceux que lit l'état d'ouverture (la caisse quand elle fait foi, sinon la fiche)
        "temps_de_preparation": not types_au_chiffre_sans_chiffre,
        "transfert": bool((await un("SELECT numero_transfert FROM mark.site WHERE id = $1", id_) or "").strip()),
        "reservation.capacite": await un("SELECT couverts_simultanes FROM mark.resto_regle_reservation WHERE site_id = $1", id_) is not None,
        "reservation.duree": bool(await un("SELECT count(*) FROM mark.resto_duree_groupe WHERE site_id = $1", id_)),
        "reservation.creneaux": bool(await un("SELECT count(*) FROM mark.resto_service WHERE site_id = $1", id_)),
        # 10B-f2 : la commune et le service ouvert (A) se complètent à l'écran après l'installation ; la base fait foi, jamais le formulaire figé.
        "adresse": bool((await un("SELECT adresse_commune FROM mark.site WHERE id = $1", id_) or "").strip()),
        "services": bool(await un("SELECT count(*) FROM mark.resto_reglage_type WHERE site_id = $1 AND ouvert AND type IN ('emporter', 'livraison', 'sur_place')", id_)),
    }
    # 10B-f2 (D3) : une zone n'est écrite qu'avec son minimum (installation) ou par le portail : sa présence ici dit que le minimum est saisi.
    faits["zones.ecrites"] = [r["nom"] for r in await connexion.fetch("SELECT nom FROM mark.resto_zone WHERE site_id = $1", id_)]
    if not zones:  # sans zone, rien à dire de leurs frais ; avec des zones, DC-1 (064) : un vide (NULL) est « non saisi », un 0 saisi est « gratuit » : la base le dit
        faits["zones.frais_et_delai"] = False
    else:
        faits["zones.frais_et_delai"] = not await un("SELECT count(*) FROM mark.resto_zone WHERE site_id = $1 AND (frais IS NULL OR delai IS NULL)", id_)
    return faits


async def faits_des_textes(connexion: asyncpg.Connection, etablissement_id: int) -> dict[str, Any]:
    """Ce que la BASE dit des données que les textes de l'agent citent (10B-f2, D1) : l'adresse de la fiche et les services ouverts. Le prompt est réécrit d'après
    elle (``gabarits.actualisation``) ; ce que le formulaire figé à l'installation dit n'y compte plus."""
    site = await connexion.fetchrow("SELECT adresse_voie, adresse_cp, adresse_insee, adresse_commune FROM mark.site WHERE id = $1", etablissement_id)
    adresse = {"voie": site["adresse_voie"], "code_postal": site["adresse_cp"], "insee": site["adresse_insee"], "commune": site["adresse_commune"]} if site else {}
    ouverts = {r["type"] for r in await connexion.fetch("SELECT type FROM mark.resto_reglage_type WHERE site_id = $1 AND ouvert", etablissement_id)}
    return {"adresse": {k: v for k, v in adresse.items() if v and str(v).strip()}, "services": [s for s in TYPES_DES_SERVICES if s in ouverts]}
