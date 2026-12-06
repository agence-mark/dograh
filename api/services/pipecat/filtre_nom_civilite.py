"""[.mark] Interdire à l'agent de PRONONCER le nom de l'appelant et sa civilité.

Pourquoi ce module existe, et pourquoi ce n'est pas une consigne de prompt
--------------------------------------------------------------------------
Cinq réécritures des consignes en deux jours (runs 749 à 753, agent n° 16) :
le nom est resté prononcé dans 2 runs vocaux sur 5, la civilité dans 2 sur 5.
**Une règle tient à l'endroit de l'action, elle cède partout ailleurs.** C'est
déjà vrai des communes, des nombres dictés et de l'annonce d'ouverture.

Où ça agit, et pourquoi PAS là où le plan le disait
---------------------------------------------------
🔴 Mesuré le 22/09 par une sonde exécutée, pas par une lecture : entre le
modèle et la voix, **il n'y a pas de phrases**. Le modèle pousse sa réponse par
morceaux de flux -- 8 frames pour « Bonjour, monsieur Dupont. », avec
``, monsieur`` et `` Dupont`` **séparément**. Un filtre posé là ne reconnaîtrait
jamais un nom, et aucun test ne le verrait : il serait vert et inopérant.

Les deux autres endroits possibles échouent chacun sur une moitié :

- un filtre de texte de la voix voit bien la phrase entière, mais ce qu'il
  retire **ne redescend pas dans la mémoire du modèle** (l'amont l'écrit :
  *« This changes only the text sent to the voice »*). L'agent croirait avoir
  dit le nom, et son tour suivant partirait de faux ;
- un processeur posé avant la voix corrige bien la mémoire du modèle, mais il
  ne voit que des morceaux.

⇒ **Décision d'Evan du 22/09 (voie C)** : un processeur placé juste avant la
voix, qui **recompose la phrase lui-même** avant de la transmettre. Il tient
les deux exigences. Il ne retarde aucun son : en envoi phrase par phrase, la
voix attend déjà la phrase complète avant de synthétiser quoi que ce soit.

Ce que le module NE fait pas
----------------------------
- ⛔ il ne touche **jamais** la fiche d'appel, le verbatim ni les variables
  extraites : on filtre ce qui se dit, jamais ce qui se note ;
- le prénom noté dans la fiche est filtré comme le nom, par la MÊME case (agent-facon-tala, C6, 30/10 : « Bertin. »
  redit seul après la prise de nom ; la décision du 22/09 qui le laissait hors périmètre est levée) ;
- ⛔ il ne filtre **pas le nom épelé**, et c'est **voulu** : l'épellation
  confirme l'information dans les deux sens et évite la boucle sans fin quand
  un appelant corrige son nom ;
- ⛔ en envoi **mot à mot**, il reste **inerte** et le journalise : un agent qui
  hache ses phrases est pire qu'un agent qui prononce un nom.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable

from loguru import logger

from api.services.pipecat.relecture_numeros import (
    CLE_RELECTURE_DES_NUMEROS,
    corriger_relecture,
    numero_de_reference,
)

from pipecat.frames.frames import (
    CancelFrame,
    EndFrame,
    Frame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

# Les civilités que l'agent peut dire. ⛔ Pas « docteur » ni « maître » : ils
# désignent un métier autant qu'une personne, et rien ne les a jamais fait dire
# à l'agent.
CIVILITES = ("monsieur", "madame", "mademoiselle")

# [.mark] M93 : le réglage d'agent qui retire le seul vocatif (« Merci Thomas » → « Merci »), éteint par défaut.
CLE_VOCATIF = "retirer_vocatif_appelant"

# Les mêmes, telles qu'elles peuvent être écrites par le modèle. Les formes
# abrégées sont rares (zéro cas sur les 3 889 phrases du corpus), mais sans
# elles « M. Untel, bonjour. » ressortait « M., bonjour. » -- relevé par la
# relecture indépendante du 22/09. Le test de zéro perte vérifie qu'elles ne
# mordent sur rien d'autre.
MOTIFS_DE_CIVILITE = (
    r"monsieur",
    r"madame",
    r"mademoiselle",
    r"mme\b",
    r"mlle\b",
    r"m\.",
)

# SA-35 (M77) : les prépositions qui ne tiennent plus sans le nom qui les suit (« pour Julien », « à Julien »). Mots de la
# langue, aucun mot de métier. ⛔ Pas « de » : « au nom de » a sa règle, et « de » nu précède trop de noms communs.
PREPOSITIONS = r"pour|à|avec|chez|par"

# Une frontière de phrase : ce qui déclenche la synthèse côté voix.
FIN_DE_PHRASE = re.compile(r"[.!?…](?:[\"'»\)]|\s|$)")


def _motif_du_nom(nom: str) -> str:
    """Le nom, échappé, acceptant les DEUX apostrophes.

    ⛔ Échappé, parce qu'un nom est une donnée saisie : « M. (Dupont) » ferait
    lever une expression régulière construite naïvement, et emporterait le tour
    de parole.

    🔴 Les deux apostrophes, dans les deux sens. La version précédente
    remplaçait ``\\'`` — une séquence que ``re.escape`` ne produit plus depuis
    Python 3.7, donc du code mort : un nom stocké « D'Arcy » (droite, comme la
    transcription l'écrit) ne reconnaissait pas « D’Arcy » (typographique,
    comme le modèle l'écrit), et le nom était prononcé. Exactement ce que ce
    module existe pour empêcher. Relevé par la relecture indépendante du 22/09.

    ⚠️ En UNE passe : remplacer les apostrophes l'une après l'autre réécrit la
    classe que la passe précédente vient d'insérer (``D['['’]]Arcy``).
    """
    return re.sub(r"['’]", "['’]", re.escape(nom.strip()))


# Les types de voie : un nom qui en est précédé est une rue, pas la personne (« rue Danton »
# chez un appelant nommé Danton). ⛔ Aucun mot de métier : ce sont des mots d'adresse.
TYPES_DE_VOIE = (
    "rue", "avenue", "av", "boulevard", "bd", "impasse", "allée", "allee", "chemin", "place", "route",
    "quai", "chaussée", "chaussee", "square", "cours", "passage", "résidence", "residence", "lotissement",
    "rond-point", "ruelle", "venelle", "sentier", "cité", "cite", "hameau", "lieu-dit", "domaine", "clos",
    "villa", "voie", "faubourg", "esplanade", "parvis", "traverse", "montée", "montee", "côte", "cote",
)
_APRES_UN_TYPE_DE_VOIE = re.compile(
    r"(?<![\w-])(?:" + "|".join(TYPES_DE_VOIE) + r")\s+(?:[\w’'.-]+\s+){0,3}$",
    re.IGNORECASE,
)

# Un nom dit « au son » : écrit autrement, prononcé pareil (« Flamand » pour « Flamant »).
_MOT_MAJUSCULE = re.compile(r"(?<![-\w])[A-ZÀ-ÖØ-ÞŒ][a-zà-öø-ÿœ’'-]{3,}(?![-\w])")
_PLANCHER_ORTHOGRAPHE = 60  # deux mots courts qui partagent un son ne sont pas le même nom


def _derriere_un_type_de_voie(texte: str, position: int) -> bool:
    """Le groupe qui commence à ``position`` suit-il un type de voie (« rue », « avenue du Général ») ?"""
    return bool(_APRES_UN_TYPE_DE_VOIE.search(texte[:position]))


def _variantes_au_son(texte: str, nom: str) -> list[str]:
    """Les mots à majuscule du texte qui se prononcent comme ``nom`` sans s'écrire pareil.

    🔑 Le son (``phonetic_fr`` ou notre clé sonore) ET une orthographe assez proche : deux mots
    qui partagent un son par hasard ne sont pas un nom. En tête de phrase, un mot courant
    (« Merci ») n'est pas un nom : la majuscule n'y prouve rien.
    """
    from api.services.communes.base import cle_phonetique, cle_sonore, normaliser

    cible = normaliser(nom).replace(" ", "")
    if len(cible) < 4:
        return []
    try:
        son_cible, son_maison = cle_phonetique(cible), cle_sonore(cible)
        from rapidfuzz import fuzz

        from api.services.lexique.analyse import mots_courants

        courants = mots_courants()
    except Exception:  # noqa: BLE001 -- sans module de son, on retombe sur le nom exact
        return []
    trouves: list[str] = []
    for trouve in _MOT_MAJUSCULE.finditer(texte):
        mot = trouve.group(0)
        norm = normaliser(mot).replace(" ", "")
        if mot.casefold() == nom.strip().casefold() or mot in trouves:
            continue
        en_tete = not re.search(r"[^.!?…\s]", texte[: trouve.start()]) or bool(
            re.search(r"[.!?…]\s*$", texte[: trouve.start()])
        )
        if en_tete and norm in courants:
            continue
        if fuzz.ratio(norm, cible) < _PLANCHER_ORTHOGRAPHE:
            continue
        meme_son = cle_phonetique(norm) == son_cible or (bool(son_maison) and cle_sonore(norm) == son_maison)
        if meme_son:
            trouves.append(mot)
    return trouves


def _porte_une_majuscule(valeur: str) -> bool:
    """Un nom de personne, par opposition au mot ordinaire de même forme.

    🔑 On regarde **chaque mot**, pas seulement le premier. Un nom à particule
    s'écrit « van Hecke », « de Vries », « Le Goff » : juger sur le premier
    caractère laissait passer le nom entier, interrupteur allumé. Relevé par la
    relecture indépendante du 22/09.
    """
    return any(mot[:1].isupper() for mot in re.split(r"[\s'’-]+", valeur) if mot)


def retirer_nom_et_civilite(
    texte: str,
    nom: str | None,
    *,
    retirer_nom: bool = False,
    retirer_civilite: bool = False,
) -> str:
    """Retire le nom et la civilité d'une phrase, sans abîmer le reste.

    **Niveau 2** (décision du 22/09) : la civilité accolée au nom, la civilité
    seule, et le nom seul **quand il porte une majuscule**.

    ⛔ Pas le nom en minuscules : « vous êtes passé chez le boulanger » ne se
    mutile pas chez un appelant nommé Boulanger. La majuscule discrimine, et
    elle ne discrimine plus en début de phrase : limite connue, écrite dans la
    notice de l'écran.

    🔑 La recouture n'agit **que si un retrait a eu lieu**. Sans cette garde, le
    prototype mangeait l'espace avant le point d'interrogation de phrases où
    rien n'avait été retiré -- il aurait parlé mal sur 100 % des appels pour en
    corriger 16 %.

    Ne lève jamais : le texte d'origine est rendu tel quel en cas de pépin.
    """
    if not texte or (not retirer_nom and not retirer_civilite):
        return texte
    try:
        nom_utilisable = (nom or "").strip() if retirer_nom else ""
        civilites = "|".join(MOTIFS_DE_CIVILITE) if retirer_civilite else ""

        morceaux = []
        if nom_utilisable:
            motif_nom = _motif_du_nom(nom_utilisable)
            # Le même nom écrit autrement mais dit pareil (« Flamand » pour « Flamant »).
            variantes = _variantes_au_son(texte, nom_utilisable)
            if variantes:
                motif_nom = "(?:" + "|".join([motif_nom, *(_motif_du_nom(v) for v in variantes)]) + ")"
            if civilites:
                # La civilité accolée au nom part d'un bloc : « monsieur Dupont ».
                morceaux.append(rf"(?:{civilites})\s+{motif_nom}")
            # ⛔ Le nom épelé n'est pas touché, et c'est voulu : un tiret ou une
            # espace entre deux lettres le sort de ce motif de lui-même. La
            # garde ci-dessous l'écrit quand même, pour qu'un futur lecteur ne
            # croie pas à un oubli.
            morceaux.append(rf"(?<![-\w]){motif_nom}(?![-\w])")
        if civilites:
            morceaux.append(rf"(?:{civilites})")

        if not morceaux:
            return texte

        # 🔑 La ponctuation de liaison part AVEC le groupe, elle n'est pas
        # nettoyée après coup. Nettoyer après coup, c'est réécrire des phrases
        # auxquelles on n'a rien retiré : le prototype mangeait ainsi l'espace
        # typographique avant « ? » -- l'agent aurait mal parlé sur 100 % des
        # appels pour en corriger 16 %.
        noyau = "|".join(f"(?:{m})" for m in morceaux)
        # [.mark] C9 : « au nom de Paul » : le lien qui précède le nom part AVEC lui, sinon il reste « au nom de. » dans la relecture.
        # SA-35 (M77, appel 2568) : de même la préposition qui le précède (« C'est noté pour Julien. » rendait « C'est noté pour. ») :
        # le groupe « pour Julien » part entier. Une adresse (« rue Julien ») n'est jamais touchée, préposition comprise.
        motif = re.compile(
            rf"(?P<avant>\s*,)?\s*(?P<lien>\b(?:(?:au nom|sous le nom)\s+d(?:e\s+|u\s+|['’]\s*)|(?:{PREPOSITIONS})\s+))?"
            rf"(?P<noyau>{noyau})(?P<apres>\s*,)?",
            re.IGNORECASE,
        )

        retraits = 0

        def _remplacer(trouve: re.Match) -> str:
            nonlocal retraits
            valeur = trouve.group("noyau")
            commence_par_civilite = valeur.lower().startswith(CIVILITES)
            if not commence_par_civilite and not _porte_une_majuscule(valeur):
                # Le nom en minuscules reste : c'est le mot ordinaire, pas la
                # personne (« passé chez le boulanger » chez M. Boulanger).
                return trouve.group(0)
            if not commence_par_civilite and _derriere_un_type_de_voie(texte, trouve.start("noyau")):
                # « rue Danton » chez un appelant nommé Danton : une adresse, pas la personne.
                return trouve.group(0)
            retraits += 1
            # « En tête » vaut aussi après une fin de phrase : « …ne quittez
            # pas. Monsieur Untel, je transfère. » doit rendre « …ne quittez
            # pas. Je transfère. », pas « …ne quittez pas., je transfère. »
            en_tete = trouve.start() == 0 or bool(
                re.search(r"[.!?…]\s*$", texte[: trouve.start()])
            )
            encadre = bool(trouve.group("avant")) and bool(trouve.group("apres"))
            # « votre poêle, monsieur Untel, est un Godin » -> les DEUX virgules
            # partent, sinon il reste « votre poêle, est un Godin ».
            # « Monsieur Untel, je répète » -> celle d'après part avec lui.
            if encadre or en_tete:
                return ""
            # ⚠️ La virgule d'avant ne part QUE si la phrase s'arrête ou change
            # de registre derrière le groupe. Sinon elle sépare deux morceaux
            # qui restent tous les deux : « D'accord, monsieur Untel, c'est
            # noté » avec la seule civilité coupée doit rendre « D'accord,
            # Untel, c'est noté », pas « D'accord Untel, c'est noté ».
            suite = texte[trouve.end() :].lstrip()
            if suite and not suite[0] in ".,;:!?…»\"')":
                return (trouve.group("avant") or "") + (trouve.group("apres") or "")
            return trouve.group("apres") or ""

        sortie = motif.sub(_remplacer, texte)
        if not retraits:
            return texte
        recousue = _recoudre(sortie)
        # 🔴 D14 (figeage-v12) : le blanc de fin de la phrase d'origine est rendu avec elle. Le découpage en phrases
        # (``FIN_DE_PHRASE``) emporte l'espace qui suit le point ; la recouture le jetait (``strip``) et la phrase
        # suivante, qui commence sans espace, se collait : « Je note Marc.Est-ce que… » (runs 143, 148).
        return recousue + texte[len(texte.rstrip()) :] if recousue else recousue
    except Exception as erreur:  # noqa: BLE001 -- l'appel doit continuer
        logger.warning(f"[.mark] Name filter failed, sentence kept as is: {type(erreur).__name__}")
        return texte


# [.mark] M93 (Casa, l'Étoile d'Or) : « Merci Thomas » malgré le prompt. Le filtre du nom coupait des phrases (M77) et il est éteint ; ce
# retrait-ci ne touche QUE l'apostrophe à la personne (le vocatif), là où le retirer laisse toujours une phrase entière :
# - en tête, après une formule de politesse : « Merci Thomas, c'est noté. » → « Merci, c'est noté. » ;
# - en tête, suivi d'une virgule : « Thomas, c'est noté. » → « C'est noté. » ;
# - en fin, après une virgule : « C'est noté, Thomas. » → « C'est noté. ».
# ⛔ Jamais au milieu, jamais après une préposition (« C'est noté pour Thomas. » reste tel quel), jamais une phrase qui n'est que le nom.
# Mots de la langue (formules de politesse), aucun mot de métier.
FORMULES_DU_VOCATIF = (
    r"merci(?:\s+beaucoup|\s+bien)?", r"bonjour", r"bonsoir", r"au\s+revoir", r"parfait", r"tr[èe]s\s+bien", r"entendu", r"d['’]accord",
    r"super", r"excellent", r"bien\s+s[ûu]r", r"oui", r"ok", r"avec\s+plaisir", r"pas\s+de\s+souci", r"c['’]est\s+not[ée]", r"bien\s+not[ée]",
    r"bienvenue", r"d[ée]sol[ée]e?", r"je\s+vous\s+en\s+prie",
)
_DEBUT_DE_PHRASE = r"(?:^|(?<=[.!?…])\s+)"


def retirer_vocatif(texte: str, noms: list[str]) -> str:
    """Retire l'appel de la personne par son nom (le vocatif), seulement en tête ou en fin de phrase. Le nom doit porter sa majuscule.
    Ne lève jamais : le texte d'origine est rendu en cas de pépin."""
    if not texte or not noms:
        return texte
    try:
        sortie = texte
        formules = "|".join(FORMULES_DU_VOCATIF)
        for nom in noms:
            nom = (nom or "").strip()
            if len(nom) < 2:
                continue
            motif_nom = rf"(?P<nom>{_motif_du_nom(nom)})(?![-\w])"

            def _majuscule(m: re.Match) -> bool:
                return m.group("nom")[:1].isupper()

            # Après une formule : « Merci Thomas. », « Merci, Thomas, c'est noté. »
            apres_formule = re.compile(rf"(?P<debut>{_DEBUT_DE_PHRASE})(?P<formule>(?:{formules}))\s*,?\s+{motif_nom}(?P<fin>\s*[,.!?…])", re.IGNORECASE)
            sortie = apres_formule.sub(lambda m: m.group("debut") + m.group("formule") + m.group("fin") if _majuscule(m) else m.group(0), sortie)
            # En tête, suivi d'une virgule : « Thomas, c'est noté. »
            en_tete = re.compile(rf"(?P<debut>{_DEBUT_DE_PHRASE}){motif_nom}\s*,\s*(?P<suite>\w)", re.IGNORECASE)
            sortie = en_tete.sub(lambda m: m.group("debut") + m.group("suite").upper() if _majuscule(m) else m.group(0), sortie)
            # En fin, après une virgule : « C'est noté, Thomas. »
            en_fin = re.compile(rf"\s*,\s*{motif_nom}(?P<fin>\s*[.!?…](?:[\"'»\)]|\s|$))", re.IGNORECASE)
            sortie = en_fin.sub(lambda m: m.group("fin") if _majuscule(m) else m.group(0), sortie)
        return sortie
    except Exception as erreur:  # noqa: BLE001 -- l'appel doit continuer
        logger.warning(f"[.mark] Vocative filter failed, sentence kept as is: {type(erreur).__name__}")
        return texte


def _recoudre(texte: str) -> str:
    """Refait une phrase lisible après un retrait, et seulement après.

    « D'accord, c'est noté, monsieur Untel. » doit donner « D'accord, c'est
    noté. », jamais « D'accord, c'est noté, . »

    ⚠️ Volontairement MINIMALE : la ponctuation de liaison est déjà partie avec
    le groupe retiré. Il ne reste ici que ce qu'un retrait peut laisser derrière
    lui. ⛔ Surtout pas de normalisation typographique générale : l'espace
    devant « ? » et « : » est correct en français, et le corpus le porte.
    """
    sortie = texte
    # Deux espaces pour un, là où le groupe se tenait.
    sortie = re.sub(r"[ \t]{2,}", " ", sortie)
    # Une phrase recollée à la précédente parce que le groupe emportait l'espace.
    sortie = re.sub(r"(?<=[.!?…])(?=[A-Za-zÀ-ÿ])", " ", sortie)
    # Un espace ou une virgule laissés devant la ponctuation de fin.
    sortie = re.sub(r"\s*,\s*(?=[.!?…])", "", sortie)
    # Un début de phrase qui commence désormais par une espace ou une virgule.
    sortie = re.sub(r"(^|(?<=[.!?…])\s)[\s,]+", r"\1", sortie)
    # Et qui commence par une minuscule après un retrait en tête :
    # « Dupont, c'est noté. » -> « C'est noté. »
    sortie = re.sub(
        r"(^|[.!?…]\s+)([a-zà-ÿ])",
        lambda m: m.group(1) + m.group(2).upper(),
        sortie,
    )
    sortie = sortie.strip()
    # Une phrase qui n'était QUE le nom ne laisse qu'un point : « Untel. » ->
    # « . ». Mieux vaut ne rien dire que dire une ponctuation seule.
    if not re.search(r"[A-Za-zÀ-ÿ0-9]", sortie):
        return ""
    return sortie


def _copie_de(frame: LLMTextFrame) -> LLMTextFrame:
    """[.mark] SA-35 : une frame NEUVE qui garde tous les champs de ``frame`` (``skip_tts``, ``append_to_context``…),
    avec son propre identifiant et ses propres métadonnées. Pipecat suit une frame par son identifiant : deux poussées
    ne doivent jamais partager le même."""
    from pipecat.utils.utils import obj_count, obj_id

    copie = copy.copy(frame)
    copie.id = obj_id()
    copie.name = f"{type(frame).__name__}#{obj_count(copie)}"
    copie.metadata = dict(getattr(frame, "metadata", None) or {})
    return copie


class FiltreNomCiviliteProcessor(FrameProcessor):
    """Recompose la phrase, la filtre, puis la transmet à la voix.

    🔑 L'état est vivant : le nom est lu **pendant** l'appel, par un rappel de
    fonction vers les variables extraites, parce qu'il n'est pas connu au
    montage du pipeline (patron de ``LectureAppelantProcessor``).

    ⛔ En mode d'envoi ``token``, le processeur laisse passer chaque morceau
    sans y toucher : recomposer les phrases y annulerait le réglage que
    quelqu'un est allé chercher, et un agent qui hache ses phrases est pire
    qu'un agent qui prononce un nom.
    """

    def __init__(
        self,
        *,
        retirer_nom: bool,
        retirer_civilite: bool,
        variables: Callable[[], dict],
        retirer_vocatif: bool = False,
        mode_envoi: str = "sentence",
        champ_du_nom: str = "nom",
        champ_du_prenom: str = "prenom",
        corriger_numeros: bool = False,
        contexte: Callable[[], dict] | None = None,
        securite_reglages=None,
        securite: Callable[[], object] | None = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        # [.mark] U3 quinquies (E68), couche 2 : les garde-fous de sortie, dans ce même passage (avant la voix).
        self._securite_reglages = securite_reglages
        self._securite = securite
        # [.mark] Plan postscriptum-note-d-abord (C10) : la relecture d'un numéro,
        # corrigée sur la phrase recomposée (même endroit, même raison que le nom).
        self._corriger_numeros = corriger_numeros
        self._contexte = contexte or (lambda: {})
        self._retirer_nom = retirer_nom
        self._retirer_civilite = retirer_civilite
        self._retirer_vocatif = retirer_vocatif  # M93 : le vocatif seul (inutile quand le nom entier est retiré)
        self._variables = variables
        self._champ_du_nom = champ_du_nom
        self._champ_du_prenom = champ_du_prenom
        self._par_phrase = str(mode_envoi) == "sentence"
        self._tampon = ""
        # La frame qui a ouvert la phrase en cours : c'est elle qu'on réémet,
        # pour ne pas perdre ses drapeaux (voir `_emettre`).
        self._porteuse: LLMTextFrame | None = None
        self._nom_deja_signale = False
        if not self._par_phrase:
            logger.info(
                "[.mark] Name/title filter inert: the text is sent to the voice "
                "word by word, where a name is split across frames."
            )

    def _nom_de_lappelant(self) -> str | None:
        try:
            variables = self._variables() or {}
            valeur = variables.get(self._champ_du_nom)
            if valeur:
                return str(valeur).strip()
            # 🔴 Dit UNE fois, et seulement quand l'interrupteur du nom est
            # allumé : sans ça, un agent dont la variable d'extraction porte un
            # autre nom que `nom` affiche un interrupteur allumé, sans effet et
            # sans une ligne de journal. Relevé par la relecture indépendante
            # du 22/09. ⚠️ C'est aussi le cas normal au tout début de l'appel,
            # avant la première extraction -- d'où le « une fois ».
            if self._retirer_nom and not self._nom_deja_signale and variables:
                self._nom_deja_signale = True
                logger.info(
                    f"[.mark] Name filter: no '{self._champ_du_nom}' among the "
                    f"extracted variables {sorted(variables)}; only the title "
                    "can be removed."
                )
            return None
        except Exception as erreur:  # noqa: BLE001 -- l'appel doit continuer
            logger.warning(f"[.mark] Caller name unreadable: {type(erreur).__name__}")
            return None

    def _prenom_de_lappelant(self) -> str | None:
        """[.mark] agent-facon-tala, C6 : le prénom noté dans la fiche, ou ``None``. ⛔ Ne lève jamais."""
        try:
            valeur = (self._variables() or {}).get(self._champ_du_prenom)
            prenom = str(valeur).strip() if valeur else ""
            return prenom if len(prenom) >= 2 else None
        except Exception as erreur:  # noqa: BLE001 -- l'appel doit continuer
            logger.warning(f"[.mark] Caller first name unreadable: {type(erreur).__name__}")
            return None

    def _noms_donnes_aux_outils(self) -> list[str]:
        """[.mark] SA-33 (appel 2559) : le prénom et le nom passés en argument d'un outil dans le tour EN COURS de la personne (les
        résultats d'outils que le moteur garde, notés de leur tour). Le greffier les écrit dans la fiche après le tour : sans ça, « Merci
        Paul » passait avant. ⛔ Ne lève jamais."""
        try:
            from api.services.workflow.fiche_au_fil_de_leau import CLE_TOUR

            contexte = self._contexte() or {}
            tour = contexte.get(CLE_TOUR)
            if tour is None:
                return []
            noms: list[str] = []
            for resultat in contexte.get("tool_results") or []:
                if not isinstance(resultat, dict) or resultat.get("tour") != tour:
                    continue
                arguments = resultat.get("arguments") if isinstance(resultat.get("arguments"), dict) else {}
                for champ in (self._champ_du_prenom, self._champ_du_nom):
                    valeur = str(arguments.get(champ) or "").strip()
                    if len(valeur) >= 2 and valeur not in noms:
                        noms.append(valeur)
            return noms
        except Exception as erreur:  # noqa: BLE001 -- l'appel doit continuer
            logger.warning(f"[.mark] Names given to tools unreadable: {type(erreur).__name__}")
            return []

    def _garde_de_securite(self, texte: str) -> str:
        """[.mark] U3 quinquies, couche 2 : noms d'outils, syntaxe, consigne récitée. Seulement sur le texte du MODÈLE. Ne lève jamais."""
        reglages = self._securite_reglages
        if reglages is None or not (reglages.jamais.outils or reglages.jamais.recitation):
            return texte
        try:
            from api.services.securite import garde_sortie, marques

            contexte_garde = self._securite() if self._securite else None
            if contexte_garde is None:
                contexte_garde = garde_sortie.Contexte()
            resultat = garde_sortie.nettoyer(texte, reglages, contexte_garde)
            if resultat.declenchements and reglages.marquer:
                appel = self._contexte()
                for d in resultat.declenchements:
                    marques.noter(appel, couche=marques.COUCHE_SORTIE, nom=d["garde"], detail=d["detail"], extrait=d["extrait"])
            return resultat.texte
        except Exception as erreur:  # noqa: BLE001 -- l'appel doit continuer
            logger.warning(f"[.mark] Safety guard failed, sentence kept as is: {type(erreur).__name__}")
            return texte

    def _filtrer(self, texte: str, modele: bool = True) -> str:
        if modele:
            texte = self._garde_de_securite(texte)
        if self._corriger_numeros:
            contexte = self._contexte()
            texte = corriger_relecture(texte, numero_de_reference(contexte), contexte)
        if self._retirer_vocatif and not self._retirer_nom:
            noms = [n for n in (self._prenom_de_lappelant(), self._nom_de_lappelant(), *self._noms_donnes_aux_outils()) if n]
            texte = retirer_vocatif(texte, list(dict.fromkeys(noms)))
        if not (self._retirer_nom or self._retirer_civilite):
            return texte
        filtre = retirer_nom_et_civilite(
            texte,
            self._nom_de_lappelant(),
            retirer_nom=self._retirer_nom,
            retirer_civilite=self._retirer_civilite,
        )
        if self._retirer_nom:
            # [.mark] C6 : le prénom de la fiche part comme le nom (même case), mêmes règles (majuscule requise,
            # jamais une adresse, jamais épelé), sans civilité (déjà traitée avec le nom).
            prenom = self._prenom_de_lappelant()
            if prenom:
                filtre = retirer_nom_et_civilite(filtre, prenom, retirer_nom=True, retirer_civilite=False)
            # SA-33 : ceux qu'un outil vient de recevoir dans ce tour, avant que la fiche ne les porte (mêmes règles).
            for nom in self._noms_donnes_aux_outils():
                filtre = retirer_nom_et_civilite(filtre, nom, retirer_nom=True, retirer_civilite=False)
        return filtre

    async def _emettre(self, texte: str, direction: FrameDirection):
        """Pousse le texte filtré en RÉUTILISANT la frame qui a ouvert la phrase.

        🔑 Réutilisée, pas reconstruite : une ``LLMTextFrame`` neuve repart avec
        les valeurs par défaut de ``skip_tts`` et ``append_to_context``, qui
        sont ``field(init=False)``. Or le routeur d'enregistrements -- le
        processeur immédiatement en amont -- pose ``skip_tts`` sur son texte
        marqueur : reconstruire la frame le renvoyait à la voix. Relevé par la
        relecture indépendante du 22/09.
        """
        porteuse = self._porteuse or LLMTextFrame(texte)
        porteuse.text = texte
        self._porteuse = None
        await self.push_frame(porteuse, direction)

    async def _vider(self, direction: FrameDirection):
        """Transmet ce qui reste en tampon, filtré."""
        if not self._tampon:
            self._porteuse = None
            return
        reste, self._tampon = self._tampon, ""
        await self._emettre(self._filtrer(reste), direction)

    def _oublier(self):
        """Jette ce qui est en tampon, sans le dire."""
        self._tampon = ""
        self._porteuse = None

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        # ⛔ Une frame marquée « ne pas dire » (le texte marqueur du routeur
        # d'enregistrements) ne rejoint JAMAIS le tampon : on vide d'abord ce
        # qui est en cours, puis on la laisse passer intacte, drapeau compris.
        if self._par_phrase and getattr(frame, "skip_tts", False):
            await self._vider(direction)
            await self.push_frame(frame, direction)
            return

        # 🔴 La parole que le MOTEUR injecte lui-même -- accueil, phrase figée
        # d'une porte, message d'outil -- ne passe pas par le modèle, donc pas
        # par le tampon. Et elle porte des variables substituées : une phrase
        # de transition écrite « Merci {nom}, je vous mets en relation » serait
        # dite en entier, les deux interrupteurs allumés. Relevé par la
        # relecture indépendante du 22/09. Elle est déjà une phrase complète :
        # on la filtre sur place, sans la bufferiser.
        if self._par_phrase and isinstance(frame, TTSSpeakFrame) and frame.text:
            frame.text = self._filtrer(frame.text, modele=False)  # une phrase du code n'est jamais gardée par la sécurité
            await self.push_frame(frame, direction)
            return

        if not self._par_phrase or not isinstance(frame, LLMTextFrame):
            if isinstance(frame, LLMFullResponseEndFrame):
                await self._vider(direction)
            elif isinstance(frame, LLMFullResponseStartFrame):
                # 🔴 Une réponse commence TOUJOURS à vide. Sans ça, une frame
                # arrivée après une interruption (la queue du tour annulé)
                # restait en tampon et se soudait au premier mot du tour
                # suivant : « un GodinOui ? ». Reproduit par la relecture
                # indépendante du 22/09. Le service de voix se réarme de la
                # même façon, sur la même frame.
                self._oublier()
            elif isinstance(frame, (InterruptionFrame, EndFrame, CancelFrame)):
                self._oublier()
            await self.push_frame(frame, direction)
            return

        if self._porteuse is None:
            self._porteuse = frame
        self._tampon += frame.text
        # On ne retient que le morceau de phrase en cours : tout ce qui est
        # terminé part immédiatement, pour ne pas retarder la voix.
        while True:
            fin = FIN_DE_PHRASE.search(self._tampon)
            if not fin:
                break
            coupe = fin.end()
            phrase, self._tampon = self._tampon[:coupe], self._tampon[coupe:]
            await self._emettre(self._filtrer(phrase), direction)
            # La phrase suivante s'ouvrira sur la prochaine frame reçue.
            # 🔴 SA-35 (M81, appels 2568 et 2569) : sur une COPIE de la frame, jamais sur la frame elle-même. Elle vient
            # d'être poussée et l'aval ne l'a pas encore lue : réécrire son texte remplaçait la phrase déjà partie par la
            # suivante, poussée deux fois (« C'est bien cela ?C'est bien cela ? », la relecture du numéro perdue). Un
            # morceau à plusieurs phrases, c'est la réponse rendue d'un bloc (relance sans flux, ``en_morceaux``).
            if self._tampon:
                self._porteuse = _copie_de(frame)


def creer_filtre_nom_civilite(
    run_configs: dict | None,
    variables: Callable[[], dict],
    contexte: Callable[[], dict] | None = None,
    voix=None,
    securite: Callable[[], object] | None = None,
) -> FiltreNomCiviliteProcessor | None:
    """Le filtre pour cet agent, ou ``None`` quand les deux interrupteurs sont
    éteints -- ce qui est le défaut, et ce qui vaut pour tout agent existant.

    ``voix`` : la configuration de la voix de l'appel. Le mode d'envoi du texte est le mode
    RÉSOLU (voix-soniox, D-10) : sous une voix Soniox réglée « mot à mot » depuis l'écran de la
    voix, le filtre sait qu'il n'est pas en phrase par phrase. Sans voix : le seul réglage d'agent,
    comme avant."""
    run_configs = run_configs or {}
    retirer_nom = bool(run_configs.get("interdire_nom_appelant"))
    retirer_civilite = bool(run_configs.get("interdire_civilite_appelant"))
    retirer_vocatif = bool(run_configs.get(CLE_VOCATIF))
    # C10 : la relecture des numéros, option par agent, éteinte par défaut.
    corriger_numeros = run_configs.get(CLE_RELECTURE_DES_NUMEROS) is True
    from api.services.securite.reglages import de_l_agent, garde_de_sortie_allumee

    reglages_securite = de_l_agent(run_configs)
    garde = garde_de_sortie_allumee(reglages_securite)
    if not retirer_nom and not retirer_civilite and not retirer_vocatif and not corriger_numeros and not garde:
        return None
    # Import tardif : ``service_factory`` importe ce module (pas de cycle au chargement).
    from api.services.pipecat.service_factory import mode_d_envoi_du_texte

    # La seule fonction qui lit le mode d'envoi (sans voix : le réglage d'agent, comme avant).
    mode_envoi = mode_d_envoi_du_texte(voix, run_configs)

    return FiltreNomCiviliteProcessor(
        retirer_nom=retirer_nom,
        retirer_civilite=retirer_civilite,
        retirer_vocatif=retirer_vocatif,
        variables=variables,
        corriger_numeros=corriger_numeros,
        contexte=contexte,
        mode_envoi=mode_envoi,
        securite_reglages=reglages_securite if garde else None,
        securite=securite,
    )
