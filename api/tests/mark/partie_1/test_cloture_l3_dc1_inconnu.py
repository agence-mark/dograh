"""[.mark] Clôture du moteur, lot 3, DC-1 / RE-1 (INV-6, principe P8 « vide = inconnu, jamais 0 ») : les frais de livraison, le minimum de commande et le temps de préparation non saisis
sont INCONNUS. L'agent ne dit jamais « gratuit » ni « pas de minimum » pour un vide : le code pose le fait « inconnu » et le modèle dit que les frais seront confirmés ;
un vide n'empêche pas d'enregistrer la commande ; un vrai 0 saisi reste un vrai 0 (gratuit).
"""

from __future__ import annotations

from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_temps import annonce_pour
from api.services.commande import moteur
from api.services.commande.porte import consignes_des_faits
from api.services.commande.resultat import Resultat
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.caisse.prises.prise_essai import PriseTest
from api.services.restauration.source_commande import SourceClasseur
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce


def _paiement(montant: int) -> dict:
    return {"moyens": [{"moyen": "carte", "montant": montant}]}


async def test_des_frais_et_un_minimum_non_saisis_sont_vides_en_base_pas_zero(commerce):
    z = await commerce.c.fetchrow("INSERT INTO mark.resto_zone (site_id, nom, forme, communes) VALUES ($1, 'Vide', 'communes', '{z}') RETURNING frais, minimum, delai", commerce.a)
    assert (z["frais"], z["minimum"], z["delai"]) == (None, None, None), dict(z)


async def test_des_frais_vides_n_empechent_pas_la_commande_et_le_modele_est_prevenu(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET frais = NULL, minimum = NULL WHERE id = $1", commerce.zones["Senlis"])
    b = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement=_paiement(2380))
    r = await CLASSEUR.enregistrer(commerce, b)
    assert r.statut == "ENREGISTREE", r  # un vide n'empêche pas d'enregistrer (DC-1) : ni les frais, ni le minimum
    assert r.faits.get("frais_inconnus") is True, r.faits
    assert len(consignes_des_faits([Resultat("OK", {"frais_inconnus": True}, "")])) == 1  # le fait a sa consigne : « les frais seront confirmés », jamais « gratuit »


async def test_temoin_un_vrai_zero_saisi_reste_gratuit(commerce):
    b = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380))
    r = await CLASSEUR.enregistrer(commerce, b)  # Proches : frais saisis à 0
    assert r.statut == "ENREGISTREE" and r.faits["total"] == 2380, r
    assert "frais_inconnus" not in r.faits, r.faits


async def _lecture(commerce, mode: str = "emporter"):
    source = SourceClasseur(commerce.c, Lieu(commerce.base, commerce.a, 1), nom_prise="test", prise=PriseTest())
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        return await moteur.heure_annoncee(source, {"mode": mode, "lignes": []}, None)


async def test_un_delai_de_retrait_vide_est_un_fait_inconnu_pas_zero_minute(commerce):
    # Règle 2, V-6 d'Evan (02/12 ; plan du lot 4 § 4, DC-1 remplacé) : plus d'heure annoncée sans le délai (``delai_type_inconnu``, ``heure_sans_le_delai``) : le délai vide
    # donne ``delai_renseigne`` faux, ni heure ni durée, et sa consigne ; vérification de remplacement : ``moteur_trois/test_ta2_annonce_manuelle.py::test_sans_chiffre_emporter``
    await commerce.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    annonce = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert annonce["delai_renseigne"] is False and annonce["annonce"] is None, annonce
    r = await _lecture(commerce)
    assert r.statut == "OK" and r.faits.get("delai_renseigne") is False and "quand_dit" not in r.faits and "heure_annoncee" not in r.faits, r
    assert len(consignes_des_faits([Resultat("OK", {"delai_renseigne": False}, "")])) == 1


async def test_temoin_un_delai_de_retrait_saisi_ne_porte_pas_la_marque(commerce):
    r = await _lecture(commerce)  # la base d'essai : emporter à 20 minutes
    assert r.statut == "OK" and r.faits.get("delai_renseigne") is True and r.faits.get("delai_minutes") == 20, r  # règle 2, V-6 : le fait est « renseigné », toujours présent


# --------------------------------------------------------------------------- #
# DC-1, suite (coordinateur, 03/12 02 h 02) : une commande à frais inconnus le GARDE écrit, et le ticket comme la caisse disent « à confirmer », jamais « 0 € »
# --------------------------------------------------------------------------- #

from api.db.bases_clients.restauration_commande import commande_complete, reecrire_la_commande  # noqa: E402
from api.services.restauration.caisse.prises import hubrise_traduction as ht  # noqa: E402
from api.services.restauration.caisse.prises import ticket as T  # noqa: E402

# Décor (R-C) : la commande a son heure ; depuis V-6 (L4-4), une commande SANS heure imprime « Heure à confirmer », hors du sujet de ces tests (les frais)
_TICKET = {"numero": "11111111-2222-3333-4444-555555555555", "numero_court": "L12", "mode": "livraison", "heure_annoncee": JEUDI_MIDI, "total": 1250,
           "client": {"telephone": "+33611111111", "prenom": "Léa"}, "lignes": [{"nom": "Regina", "quantite": 1}], "adresse": {"voie": "1 rue X", "commune": "Senlis"}}


def test_le_ticket_d_une_livraison_a_frais_inconnus_dit_a_confirmer_et_un_total_hors_frais():
    """Client « Une regina en livraison. » (frais de la zone non saisis) : le ticket dit « Frais de livraison : à confirmer », le total dit qu'il est hors frais."""
    lignes = T.lignes_du_ticket({**_TICKET, "frais": 0, "frais_inconnus": True})
    assert ("texte", "Frais de livraison : à confirmer") in lignes, lignes
    total = next(texte for style, texte in lignes if style == "total")
    assert "hors frais de livraison" in total.lower() and "12,50 €" in total, total
    assert not any("0,00 €" in texte for _, texte in lignes), lignes  # jamais « 0 € » de frais
    assert "à confirmer" in T.en_texte(lignes).decode() and "à confirmer" in T.en_markup(lignes).decode()


def test_temoin_des_frais_saisis_a_3_euros_s_impriment_comme_avant():
    lignes = T.lignes_du_ticket({**_TICKET, "frais": 300, "total": 1550})
    assert ("texte", "Livraison : 3,00 €") in lignes and ("total", "TOTAL 15,50 €") in lignes, lignes
    assert not any("à confirmer" in texte or "hors frais" in texte.lower() for _, texte in lignes)


def test_temoin_des_frais_saisis_a_0_ne_disent_ni_a_confirmer_ni_hors_frais():
    lignes = T.lignes_du_ticket({**_TICKET, "frais": 0})  # un vrai 0 : le ticket d'avant n'a aucune ligne de frais, il reste ainsi
    assert ("total", "TOTAL 12,50 €") in lignes, lignes
    assert not any("livraison :" in texte.lower() or "à confirmer" in texte for _, texte in lignes), lignes


def test_la_caisse_hubrise_recoit_a_confirmer_et_aucun_frais_a_zero():
    corps = ht.commande_vers_hubrise({**_TICKET, "frais": 0, "frais_inconnus": True, "paiement": {}, "remises": [], "lignes": [
        {"nom": "Regina", "code_caisse": "R", "prix_unitaire": 1250, "quantite": 1}]})
    assert "charges" not in corps, corps
    assert "Frais de livraison : à confirmer" in corps["customer"]["delivery_notes"], corps


async def _colonne(commerce, numero: str):
    return await commerce.c.fetchval("SELECT frais_inconnus FROM mark.resto_commande WHERE numero = $1", __import__("uuid").UUID(numero))


async def test_une_commande_a_frais_inconnus_l_ecrit_a_l_enregistrement_et_la_commande_complete_le_rend(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET frais = NULL, minimum = NULL WHERE id = $1", commerce.zones["Senlis"])
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement=_paiement(2380)))
    assert r.statut == "ENREGISTREE", r
    assert await _colonne(commerce, r.faits["numero"]) is True
    complete = await commande_complete(commerce.c, commerce.a, r.faits["numero"])
    assert complete["frais_inconnus"] is True and complete["frais"] == 0, complete
    assert ("texte", "Frais de livraison : à confirmer") in T.lignes_du_ticket(complete)


async def test_temoin_une_commande_a_frais_saisis_ou_a_emporter_n_a_pas_la_marque(commerce):
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380)))
    assert await _colonne(commerce, r.faits["numero"]) is False  # frais saisis à 0
    e = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(appel_id="appel-2", client={"telephone": "+33600000002", "prenom": "Bob"}))
    assert await _colonne(commerce, e.faits["numero"]) is False


async def test_la_reecriture_met_la_marque_a_jour_dans_les_deux_sens(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET frais = NULL, minimum = NULL WHERE id = $1", commerce.zones["Senlis"])
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380)))
    numero = r.faits["numero"]
    assert await commerce.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", __import__("uuid").UUID(numero)) == "retenue"
    assert await _colonne(commerce, numero) is False
    vers_inconnus = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement=_paiement(2380))
    assert (await reecrire_la_commande(commerce.c, commerce.a, numero, vers_inconnus, "relu-2")).statut == "ENREGISTREE"
    assert await _colonne(commerce, numero) is True
    vers_saisis = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380))
    assert (await reecrire_la_commande(commerce.c, commerce.a, numero, vers_saisis, "relu-3")).statut == "ENREGISTREE"
    assert await _colonne(commerce, numero) is False


# --------------------------------------------------------------------------- #
# DC-1, suites de l'audit (coordinateur, 03/12 02 h 22, applique P8) : le total est dit « hors frais » AVANT le « oui » ; le minimum vide ne refuse jamais et est un fait ;
# le banc rend aussi frais_inconnus.
# --------------------------------------------------------------------------- #

from api.services.commande import moteur as _moteur  # noqa: E402
from api.tests.mark.test_commande_kebab_sa52 import ADRESSE, Appel, kebab  # noqa: E402, F401


async def _livraison_prete(kebab, *, frais, minimum=None, gratuite_des=None):
    await kebab.c.execute("UPDATE mark.resto_zone SET frais = $2, minimum = $3, gratuite_des = $4 WHERE site_id = $1", kebab.a, frais, minimum, gratuite_des)
    a = await Appel(kebab).charger()
    await _moteur.choisir_mode(a.source, a.p, a.regles, "livraison")
    adresse = await _moteur.verifier_adresse(a.source, a.p, a.regles, ADRESSE)
    assert adresse.statut == "RETENU", adresse
    return a, adresse


async def test_la_relecture_dit_les_frais_inconnus_avant_le_oui(kebab):
    """Client « Un tiramisu en livraison. » (frais non saisis) : la relecture porte frais_inconnus ; le modèle dit « hors frais de livraison, que le restaurant vous confirmera »."""
    a, _ = await _livraison_prete(kebab, frais=None)
    assert (await a.ajouter("tiramisu")).statut == "OK"
    chiffre = await _moteur.chiffrer_le_panier(a.source, a.p, a.regles)
    r = _moteur.poser_la_relecture(a.source, a.p, chiffre)
    assert r.faits.get("frais_inconnus") is True, r.faits


async def test_voir_commande_dit_les_frais_inconnus(kebab):
    a, _ = await _livraison_prete(kebab, frais=None)
    await a.ajouter("tiramisu")
    r = await _moteur.voir_commande(a.source, a.p, a.regles)
    assert r.statut == "OK" and r.faits.get("frais_inconnus") is True, r.faits


async def test_l_etat_apres_un_ajout_dit_les_frais_inconnus(kebab):
    a, _ = await _livraison_prete(kebab, frais=None)
    r = await a.ajouter("tiramisu")
    assert r.faits.get("frais_inconnus") is True, r.faits


async def test_un_seuil_de_gratuite_atteint_avec_des_frais_vides_dit_livraison_offerte_sans_frais_inconnus(kebab):
    a, _ = await _livraison_prete(kebab, frais=None, gratuite_des=1)
    await a.ajouter("tiramisu")
    chiffre = await _moteur.chiffrer_le_panier(a.source, a.p, a.regles)
    r = _moteur.poser_la_relecture(a.source, a.p, chiffre)
    assert "frais_inconnus" not in r.faits, r.faits
    assert (await _moteur.voir_commande(a.source, a.p, a.regles)).faits.get("livraison_offerte") is True


async def test_temoin_des_frais_saisis_a_3_euros_ne_portent_pas_la_marque(kebab):
    a, _ = await _livraison_prete(kebab, frais=300)
    r = await a.ajouter("tiramisu")
    assert "frais_inconnus" not in r.faits and r.faits["frais"] == 300, r.faits
    chiffre = await _moteur.chiffrer_le_panier(a.source, a.p, a.regles)
    assert "frais_inconnus" not in _moteur.poser_la_relecture(a.source, a.p, chiffre).faits
    assert "frais_inconnus" not in (await _moteur.voir_commande(a.source, a.p, a.regles)).faits


async def test_un_minimum_vide_ne_refuse_jamais_et_le_fait_minimum_inconnu_est_donne(kebab):
    """Client « C'est au 5 rue Louis Boilet. » (minimum non saisi) : l'adresse est retenue, aucun refus ; le fait minimum_inconnu est donné au modèle."""
    a, adresse = await _livraison_prete(kebab, frais=300, minimum=None)
    assert adresse.faits.get("minimum_inconnu") is True and "minimum_dit" not in adresse.faits, adresse.faits
    r = await a.ajouter("tiramisu")
    assert r.statut == "OK" and "minimum_non_atteint" not in r.faits, r
    assert len(consignes_des_faits([Resultat("OK", {"minimum_inconnu": True}, "")])) == 1  # le fait a sa consigne : « le restaurant vous le confirmera »


async def test_temoin_un_minimum_saisi_se_dit_comme_avant(kebab):
    _, adresse = await _livraison_prete(kebab, frais=300, minimum=1500)
    assert adresse.faits.get("minimum_dit") == "quinze euros" and "minimum_inconnu" not in adresse.faits, adresse.faits


async def test_un_minimum_a_zero_saisi_n_est_pas_inconnu(kebab):
    _, adresse = await _livraison_prete(kebab, frais=300, minimum=0)
    assert "minimum_inconnu" not in adresse.faits and "minimum_dit" not in adresse.faits, adresse.faits


async def test_le_banc_rend_aussi_frais_inconnus(commerce):
    from api.db.bases_clients.restauration_salle_ecran import commandes_de_l_appel
    from api.schemas.restauration_salle import CommandesDeLAppel

    await commerce.c.execute("UPDATE mark.resto_zone SET frais = NULL, minimum = NULL WHERE id = $1", commerce.zones["Senlis"])
    b = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement=_paiement(2380))
    assert (await CLASSEUR.enregistrer(commerce, b)).statut == "ENREGISTREE"
    lues = await commandes_de_l_appel(commerce.c, commerce.a, b["appel_id"])
    assert lues and lues[0]["frais_inconnus"] is True, lues
    assert CommandesDeLAppel(appel_id=b["appel_id"], commandes=lues).commandes[0].frais_inconnus is True
    e = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(appel_id="appel-2", client={"telephone": "+33600000002", "prenom": "Bob"}))
    assert (await commandes_de_l_appel(commerce.c, commerce.a, "appel-2"))[0]["frais_inconnus"] is False and e.statut == "ENREGISTREE"


from api.tests.mark.equipe_commun import client_http, sans_preparation_des_organisations  # noqa: E402, F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: E402, F401
from api.tests.mark.test_restauration_ecran_routes import RACINE, _cas  # noqa: E402


async def test_la_route_de_l_ecran_garde_un_vide_vide_a_l_ecriture_et_a_la_reecriture(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Écran Livraison : une zone enregistrée sans frais ni minimum (champ laissé vide, ``null``) reste NULL en base, rouverte puis réenregistrée comme rendue elle reste NULL ;
    un 0 saisi reste un vrai 0 et des frais saisis restent saisis."""
    from api.db.bases_clients import connexion as schema

    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    url = f"{RACINE}/etablissements/{etab}/livraison/zones"
    vide = {"nom": "Zone 1", "forme": "rayon", "cercle_km": 5, "frais": None, "minimum": None, "delai": None}
    async with client_http() as c:
        ecrit = await c.put(url, json={"zones": [vide]}, headers=cas.session)
        assert ecrit.status_code == 200, ecrit.text
        zone = ecrit.json()["zones"][0]
        assert (zone["frais"], zone["minimum"], zone["delai"]) == (None, None, None), zone
        # rouverte, réenregistrée telle que rendue : toujours vide
        relue = ecrit.json()["zones"][0]
        assert (await c.put(url, json={"zones": [{**vide, "id": relue["id"]}]}, headers=cas.session)).status_code == 200
        base_apres = await schema.connecter(cas.base_a)
        try:
            apres = await base_apres.fetchrow("SELECT frais, minimum, delai FROM mark.resto_zone WHERE site_id = $1", etab)
        finally:
            await base_apres.close()
        assert (apres["frais"], apres["minimum"], apres["delai"]) == (None, None, None), dict(apres)  # DC-1 (second audit, 03/12) : la zone reste NULL en base après la réécriture
        zeros = {**vide, "id": relue["id"], "frais": 0, "minimum": 0}
        rendu = (await c.put(url, json={"zones": [zeros]}, headers=cas.session)).json()["zones"][0]
        assert (rendu["frais"], rendu["minimum"]) == (0, 0), rendu  # un 0 saisi est un vrai 0 (gratuit, pas de minimum)
    base = await schema.connecter(cas.base_a)
    try:
        ligne = await base.fetchrow("SELECT frais, minimum FROM mark.resto_zone WHERE site_id = $1", etab)
    finally:
        await base.close()
    assert (ligne["frais"], ligne["minimum"]) == (0, 0)


# --------------------------------------------------------------------------- #
# DC-1, second audit (coordinateur, 03/12 02 h 42, P8) : la MENTION « hors frais de livraison » est portée par le CODE dans les trois phrases verrouillées du total ;
# les tests vérifient la phrase DITE, pas seulement le fait.
# --------------------------------------------------------------------------- #

from api.services.commande import porte as PORTE  # noqa: E402
from api.services.phrases.catalogue import TOTAL_APRES_CORRECTION, TOTAL_RELECTURE  # noqa: E402

_HORS_FRAIS = "hors frais de livraison que le restaurant vous confirmera"


def _p_relecture(motif: str, inconnus: bool) -> tuple[dict, dict]:
    relecture = {"motif_du_total": motif, "total": 2380, "jeton": "j1", **({"frais_inconnus": True} if inconnus else {})}
    return {"relecture": relecture}, {"type": "relecture", "nee_au_tour": 1}


def _dite_par_le_code(p: dict, nee: dict) -> str:
    phrase = PORTE._phrase_du_total(None, p, nee)
    assert phrase, "le code doit dire le total"
    return phrase


def test_la_relecture_a_frais_inconnus_dit_hors_frais_avant_la_question():
    p, nee = _p_relecture(TOTAL_RELECTURE, True)
    phrase = _dite_par_le_code(p, nee)
    assert _HORS_FRAIS in phrase and "{total}" not in phrase and phrase.endswith("?"), phrase
    assert phrase.index(_HORS_FRAIS) < phrase.index("?"), phrase  # la mention est dite AVANT la question « c'est bon ? »


def test_le_total_apres_ajout_a_frais_inconnus_dit_hors_frais():
    p, nee = _p_relecture(TOTAL_APRES_CORRECTION, True)
    phrase = _dite_par_le_code(p, nee)
    assert "maintenant" in phrase and _HORS_FRAIS in phrase and phrase.endswith("?"), phrase


def test_temoin_des_frais_saisis_gardent_la_phrase_du_total_inchangee():
    for motif in (TOTAL_RELECTURE, TOTAL_APRES_CORRECTION):
        p, nee = _p_relecture(motif, False)
        phrase = _dite_par_le_code(p, nee)
        assert "hors frais" not in phrase and "c'est bon" in phrase and phrase.count("?") == 1, phrase  # phrase du catalogue, inchangée


def test_la_phrase_dite_est_celle_que_l_accord_controle():
    """Le jeton de la relecture et le texte à dire sont notés à l'état du tour : la phrase avec la mention est celle qu'il faut DIRE pour que le « oui » vaille."""
    from api.services.actions_communes import parole as PAROLE

    p, nee = _p_relecture(TOTAL_RELECTURE, True)
    fiche: dict = {}
    ctx = type("Ctx", (), {"fiche": fiche})()
    phrase = PORTE._phrase_du_total(ctx, p, nee)
    assert PAROLE.etat_du_tour(fiche).total_a_dire == {"jeton": "j1", "texte": phrase} and _HORS_FRAIS in phrase


def test_une_commande_enregistree_a_frais_inconnus_puis_changee_dit_hors_frais_au_nouveau_total():
    p = {"enregistree": {"total": 2380}, "version": 3}
    dernier = Resultat("ENREGISTREE", {"remplace": "L11", "numero_court": "L11", "total": 2380, "frais_inconnus": True}, "")
    phrase = PORTE._phrase_du_changement(None, p, dernier)
    assert phrase and "maintenant" in phrase and _HORS_FRAIS in phrase and "{total}" not in phrase, phrase


def test_temoin_une_commande_changee_a_frais_saisis_garde_sa_phrase():
    p = {"enregistree": {"total": 2380}, "version": 3}
    dernier = Resultat("ENREGISTREE", {"remplace": "L11", "numero_court": "L11", "total": 2380}, "")
    phrase = PORTE._phrase_du_changement(None, p, dernier)
    assert phrase and "hors frais" not in phrase and phrase in {"Votre commande fait maintenant vingt-trois euros quatre-vingts.", "Elle fait maintenant vingt-trois euros quatre-vingts."}, phrase


async def test_la_relecture_pose_le_fait_dans_la_relecture_pour_que_le_code_dise_la_mention(kebab):
    """De bout en bout : une relecture née de frais vides porte ``frais_inconnus`` dans l'état de la relecture (lu par ``_phrase_du_total``) ; frais saisis : rien."""
    a, _ = await _livraison_prete(kebab, frais=None)
    assert (await a.ajouter("tiramisu")).statut == "OK"
    chiffre = await _moteur.chiffrer_le_panier(a.source, a.p, a.regles)
    _moteur.poser_la_relecture(a.source, a.p, chiffre)
    assert a.p["relecture"].get("frais_inconnus") is True, a.p["relecture"]
    assert _HORS_FRAIS in _dite_par_le_code(a.p, {"type": "relecture", "nee_au_tour": 1})
    b, _ = await _livraison_prete(kebab, frais=300)
    assert (await b.ajouter("tiramisu")).statut == "OK"
    _moteur.poser_la_relecture(b.source, b.p, await _moteur.chiffrer_le_panier(b.source, b.p, b.regles))
    assert not b.p["relecture"].get("frais_inconnus"), b.p["relecture"]


# --------------------------------------------------------------------------- #
# DC-1, troisième audit (coordinateur, 03/12 02 h 59, P8) : le rendu de monnaie se dit « avant les frais de livraison » quand les frais sont inconnus ;
# la consigne au modèle ne lui demande plus de dire « hors frais » (le code le dit) ; la marque des frais inconnus entre dans le test « même relecture ».
# --------------------------------------------------------------------------- #

_AVANT_FRAIS = "avant les frais de livraison"


def _rendu_dit(inconnus: bool) -> str:
    dernier = Resultat("ENREGISTREE", {"rendu": {"billet": 5000, "monnaie": 2620}, **({"frais_inconnus": True} if inconnus else {})}, "")
    phrase = PORTE._phrase_du_rendu(None, {"version": 0}, dernier)
    assert phrase and "{" not in phrase, phrase
    return phrase


def test_le_rendu_de_monnaie_a_frais_inconnus_dit_avant_les_frais_de_livraison():
    phrase = _rendu_dit(True)
    assert _AVANT_FRAIS in phrase and "cinquante euros" in phrase and "vingt-six euros vingt" in phrase and phrase.endswith("."), phrase


def test_temoin_le_rendu_de_monnaie_a_frais_saisis_est_inchange():
    assert "frais" not in _rendu_dit(False)


def test_la_consigne_des_frais_inconnus_laisse_le_total_hors_frais_a_gemma():
    consigne = PORTE.A_FAIRE_DES_FAITS["frais_inconnus"]
    # une seule voix (T5) : Gemma dit le total hors frais (la ligne de l'état le lui donne), plus aucune phrase « dite par le code »
    assert "le code dit" not in consigne and "gratuit" in consigne and "aucun montant" in consigne, consigne


async def test_un_oui_donne_a_frais_saisis_ne_vaut_plus_quand_les_frais_deviennent_inconnus(kebab):
    """Client « Oui » (frais saisis à zéro, relecture entendue ; le total ne change pas) puis les frais deviennent inconnus : la relecture est refaite, l'accord d'avant ne vaut plus."""
    from api.services.commande import etape as ETAPE

    a, _ = await _livraison_prete(kebab, frais=0)
    assert (await a.ajouter("tiramisu")).statut == "OK"
    _moteur.poser_la_relecture(a.source, a.p, await _moteur.chiffrer_le_panier(a.source, a.p, a.regles))
    ETAPE.transition(a.p, ETAPE.ACCORD_DONNE)
    assert ETAPE.accord(a.p)
    _moteur.poser_la_relecture(a.source, a.p, await _moteur.chiffrer_le_panier(a.source, a.p, a.regles))
    assert ETAPE.accord(a.p), "témoin : la même relecture garde l'accord"
    await kebab.c.execute("UPDATE mark.resto_zone SET frais = NULL WHERE site_id = $1", kebab.a)
    chiffre = await _moteur.chiffrer_le_panier(a.source, a.p, a.regles)
    assert chiffre.faits.get("frais_inconnus") is True
    _moteur.poser_la_relecture(a.source, a.p, chiffre)
    assert not ETAPE.accord(a.p), "les frais sont devenus inconnus : le « oui » entendu sans cette mention ne vaut plus"


async def test_finaliser_ne_prend_pas_un_oui_donne_frais_saisis_quand_les_frais_sont_devenus_inconnus(kebab):
    """Vrai chemin (``_finaliser``) : « oui » entendu frais à zéro, frais vidés ensuite, client « en espèces » : la commande ne s'enregistre pas, la relecture est refaite (DC-1, P8)."""
    from api.services.commande.moteur import enregistrement

    a, _ = await _livraison_prete(kebab, frais=0)
    assert (await a.ajouter("tiramisu")).statut == "OK"
    from api.services.commande import etape as ETAPE

    _moteur.poser_la_relecture(a.source, a.p, await _moteur.chiffrer_le_panier(a.source, a.p, a.regles))
    ETAPE.transition(a.p, ETAPE.ACCORD_DONNE)
    await kebab.c.execute("UPDATE mark.resto_zone SET frais = NULL WHERE site_id = $1", kebab.a)
    r = await enregistrement._finaliser(a.source, a.p, a.regles, getattr(a, "appelant", None) or enregistrement.Appelant(None, None), moyen="especes")
    assert r.statut != "ENREGISTREE" and r.manque == "relecture", (r.statut, r.manque)
    assert a.p["relecture"].get("frais_inconnus") is True and not ETAPE.accord(a.p), a.p["relecture"]
