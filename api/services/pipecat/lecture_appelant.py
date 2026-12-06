"""[.mark] Read the caller's numbers and towns in ONE step, right before the model.

Why this module exists
----------------------
Two steps used to read the caller: the conversion of dictated numbers, BEFORE
the user aggregator (2026-09-15), and the town check, AFTER it (2026-09-16).
The bench of 2026-09-16 showed they never met: the conversion froze ONE
reading of a postal code ("soixante sept cent quarante" -> 67140) and the town
check never saw a postal code said in words. The plan nombres-dictes (N1)
replaces both with this single step, the only place that has at once the
caller's words, the current step, the list of communes and the call's record.

What the model reads (who does what, by switch)
-----------------------------------------------
+----------------------+-------------------------------+-------------------------------------+
|                      | conversion off                | conversion on                       |
+======================+===============================+=====================================+
| town check off       | no step (build_pipeline gets  | numbers in digits, amount and       |
|                      | None: the list of before)     | reference notes, ``nombres_lus``    |
+----------------------+-------------------------------+-------------------------------------+
| town check on        | words kept; the reader helps  | everything                          |
|                      | the towns only (postal codes, |                                     |
|                      | departments, N6); town note   |                                     |
+----------------------+-------------------------------+-------------------------------------+

- Town notes only at steps that collect a town (``etape_concernee``, 2026-09-16),
  by the agent's variable names (``variables_commune``, 2026-09-17): the call
  and the keyboard read the same setting.
- Reference notes only at steps that collect a variable starting with
  ``reference`` (N4), now the agent's setting ``variables_reference``. Digits at
  every step.
- Plan fiche-au-fil-de-leau, lot 2 (D9): with the record switched on, the two
  triggers read the fields of the AGENT's record instead of the current step's
  variables, so a town given at any step is checked. Off: exactly as before.
- 🔒 N1: the recorded transcript keeps the caller's WORDS. The aggregator
  records the text it wrote before this step changes the context message;
  the model, the variable extraction and the call's context read the digits.
- French only: for another language the reader does not run, and the town
  check works as on 2026-09-16 (five digits only).
- No effect in realtime mode (no transcription step).

⛔ What it must never do
- Hold the audio: reading and analysis run in a worker thread (T10).
- Cost the call: any failure leaves the message as it was, with a warning (T9).
- Read twice: a message already examined, or already carrying a note, is left
  alone; a context sent again after a tool call is not rewritten again (T8).
- T7 caveat, as in the town check: a provisional context (``speculation``) is
  read and its record marked ``provisoire``, but a confirmed early answer
  writes the real message without passing here. Dormant (Flux's eager end of
  turn is not enabled).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from types import SimpleNamespace
from typing import Callable

from api.schemas.organization_preferences import AdresseEtablissement
from api.schemas.workflow_configurations import (
    DEFAULT_VARIABLES_REFERENCE,
    WorkflowConfigurationDefaults,
    decouper_variables_commune,
)
from api.services.communes.analyse import SURE as SURE_COMMUNE
from api.services.communes.base import charger_base, obtenir_base
from api.services.communes.force import appliquer_la_force, ecarter_le_nom, signe_de_lieu
from api.services.communes.mention import deja_mentionne as commune_deja_mentionnee
from api.services.communes.mention import mentionner
from api.services.communes.sons import precharger as precharger_sons
from api.services.epellation.lecture import lire as lire_epellations
from api.services.epellation.mention import deja_mentionne as epellation_deja_mentionnee
from api.services.epellation.mention import mentionner_epellations
from api.services.lexique.epellation import formes_des_termes, terme_epele
from api.services.lexique.correction import MARQUE as MARQUE_LEXIQUE
from api.services.nombres import lecture as lecteur
from api.services.nombres.lecture import (
    CODE_POSTAL,
    MONTANT,
    LectureMessage,
    analyser_message,
    decoller_les_chiffres,
    reecrire,
)
from api.services.nombres.mention import deja_mentionne as nombres_deja_mentionnes
from api.services.nombres.mention import mentionner_nombres
from api.services.pipecat.conversion_nombres import (
    conversion_allumee,
    langue_agent_francaise,
)
from api.services.pipecat.verification_communes import (
    CLE_TRACE,
    CLE_TRACE_EPELLATIONS,
    CLE_TRACE_VOIES,
    VARIABLES_PAR_DEFAUT,
    annoter_texte,
    epellation_allumee,
    etape_concernee,
    interrupteur_allume,
    sons_allumes,
    trace_de,
    variables_commune,
    voies_allumees,
)
from api.services.voies import base as base_voies
from api.services.voies.analyse import SURE as VOIE_SURE
from api.services.voies.analyse import Detection as DetectionVoie
from api.services.voies.analyse import analyser as analyser_voie
from api.services.voies.mention import deja_mentionne as voie_deja_mentionnee
from api.services.voies.mention import mentionner_voie
from loguru import logger

from pipecat.frames.frames import Frame, LLMContextFrame, StartFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

CLE_TRACE_NOMBRES = "nombres_lus"
# Lot 1 du chantier postscriptum-et-communes (11/10) : les communes lues sur le nom de la
# personne, écartées ; gardées à part pour que le banc les relise, jamais lues par la fiche.
CLE_TRACE_COMMUNES_ECARTEES = "communes_ecartees"


VARIABLES_REFERENCE_PAR_DEFAUT = decouper_variables_commune(
    DEFAULT_VARIABLES_REFERENCE, DEFAULT_VARIABLES_REFERENCE
)


def etape_reference(
    noeud, variables: tuple[str, ...] = VARIABLES_REFERENCE_PAR_DEFAUT
) -> bool:
    """Does this step collect a reference? (N4) By variable name, like the towns.

    The default (``reference*``) is the rule written here until the lot 2 of
    fiche-au-fil-de-leau: a name that starts with ``reference``.
    """
    return etape_concernee(noeud, variables)


def variables_reference(run_configs: dict | None) -> tuple[str, ...]:
    """The agent's reference variable names, read alone (null or blank = default).

    An unreadable value falls back to the default with a warning, like the towns.
    """
    try:
        valeur = WorkflowConfigurationDefaults.model_validate(
            {"variables_reference": (run_configs or {}).get("variables_reference")}
        ).variables_reference
        return decouper_variables_commune(valeur, DEFAULT_VARIABLES_REFERENCE)
    except Exception as erreur:  # noqa: BLE001 -- the call must go on
        logger.warning(
            f"[.mark] Reference variable names unreadable, default used "
            f"({DEFAULT_VARIABLES_REFERENCE}): {type(erreur).__name__}"
        )
        return VARIABLES_REFERENCE_PAR_DEFAUT


def champs_de_la_fiche(run_configs: dict | None) -> tuple[str, ...] | None:
    """The fields of the agent's record when the switch is on, else ``None``."""
    from api.services.workflow.fiche_au_fil_de_leau import ReglagesFiche

    reglages = ReglagesFiche.depuis(run_configs)
    return None if reglages is None else tuple(c.nom for c in reglages.champs)


def champs_de_nom_de_la_fiche(run_configs: dict | None) -> tuple[str, ...]:
    """Lot 1 (11/10) : les champs de la fiche qui portent le nom d'une personne, vide fiche éteinte."""
    from api.schemas.fiche_agent import est_un_champ_de_nom
    from api.services.workflow.fiche_au_fil_de_leau import ReglagesFiche

    reglages = ReglagesFiche.depuis(run_configs)
    return () if reglages is None else tuple(c.nom for c in reglages.champs if est_un_champ_de_nom(c))


def _noms_notes(consigner, champs_nom: tuple[str, ...]) -> tuple[str, ...]:
    """Les noms déjà notés à la fiche de l'appel, lus par le consignateur."""
    valeur = getattr(consigner, "valeur", None)
    if not champs_nom or not callable(valeur):
        return ()
    noms = []
    for champ in champs_nom:
        v = valeur(champ)
        if isinstance(v, str) and v.strip():
            noms.append(v.strip())
    return tuple(noms)


def etape_vue_par_la_fiche(noeud, champs: tuple[str, ...] | None):
    """D9: with the record on, the triggers see the record's fields as the
    step's variables, whatever the step. The step keeps its NAME, for the
    traces. ``None`` = the real step, unchanged."""
    if champs is None:
        return noeud
    return SimpleNamespace(
        name=getattr(noeud, "name", None),
        extraction_variables=[SimpleNamespace(name=nom) for nom in champs],
    )


def _nom_etape(noeud) -> str | None:
    return getattr(noeud, "name", None)


def _trace_voie(detection: DetectionVoie, etape: str | None) -> dict:
    """What the bench reads back for one street (plan, lot 5).

    ⚠️ ``numero_present`` is recorded and NEVER said to the model (Q5): an
    incomplete base must not make a caller repeat their own number.
    """
    return {
        "etape": etape,
        "entendu": detection.entendu,
        "statut": detection.statut,
        "voie_retenue": detection.retenue or None,
        "propositions": [
            {
                "nom": p.nom,
                "score": round(p.score, 1),
                "numero_present": p.numero_present,
            }
            for p in detection.propositions
        ],
        "par_son": detection.par_son,
    }


def _trace_epellation(epellation, etape: str | None, termes: dict | None = None) -> dict:
    """What the bench reads back for one spelling.

    🔑 ``entendu`` is what the other session's name filter needs to compare the
    HEARD form as well as the extracted one (point I1 of the plan, section 5).
    """
    trace = {"etape": etape, "entendu": epellation.entendu, "epele": epellation.epele}
    # 🆕 courriel-dicte (D3) : une adresse, et son domaine proche d'un connu, pour le
    # greffier et le banc (il lit les traces, pas la note).
    if getattr(epellation, "courriel", False):
        trace["courriel"] = True
        if epellation.domaine_proche:
            trace["domaine_proche"] = epellation.domaine_proche
    # Lot 1 bis : une lettre que son mot ne confirme pas (« B comme Parapluie »).
    if getattr(epellation, "doutes", ()):
        trace["doutes"] = list(epellation.doutes)
    # Q6 (plan « le lexique ») : ces lettres épellent un terme du lexique.
    terme = terme_epele(epellation.epele, termes)
    if terme:
        trace["terme_du_lexique"] = terme
    return trace


def _trace_nombre(nombre, choix, etape: str | None) -> dict:
    """What the bench reads back for one number (T7)."""
    retenu = choix.code if (nombre.type == CODE_POSTAL and choix is not None) else None
    if nombre.type == CODE_POSTAL:
        lectures = list(nombre.lectures_cp)
    elif nombre.type == MONTANT:
        lectures = list(nombre.montants)
    elif nombre.lectures_tel:
        # C2 (run 965) : un téléphone que les mots disent de plusieurs façons.
        lectures = list(nombre.lectures_tel)
    else:
        lectures = []
    return {
        "etape": etape,
        "entendu": nombre.entendu,
        "type": nombre.type,
        "ecrit": retenu or nombre.ecrit,
        "lectures": lectures,
        "retenu": retenu,
        "statut": choix.statut if choix is not None else None,
    }


# The word that stands in for an address while the other modules read the sentence:
# letters only, read by none of them (no number, no town, no street).
ABRI = "courrielabrite"


# actions-sures-et-parite-clavier, lot C (run 2040) : une adresse déjà ÉCRITE (« marc.henry@gmail.com », tapée au
# clavier ou mise en forme par la transcription) est abritée comme une adresse dictée ; « marc » y était lu commune.
_ADRESSE_ECRITE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)


def _abriter_les_adresses(texte: str, epellations: list) -> tuple[str, dict[str, str]]:
    """``texte`` with every address read (dictated or already written) replaced by a stand-in word, and the way
    back. Never raises: on any doubt, ``texte`` unchanged."""
    try:
        places = [(e.debut, e.fin) for e in epellations if getattr(e, "courriel", False)]
        for trouvee in _ADRESSE_ECRITE.finditer(texte):
            if not any(debut < trouvee.end() and trouvee.start() < fin for debut, fin in places):
                places.append((trouvee.start(), trouvee.end()))
        if not places:
            return texte, {}
        abris: dict[str, str] = {}
        for rang, (debut, fin) in sorted(enumerate(places), key=lambda x: -x[1][0]):
            mot = f"{ABRI}{chr(ord('a') + rang)}"
            abris[mot] = texte[debut:fin]
            texte = texte[:debut] + mot + texte[fin:]
        return texte, abris
    except Exception:  # noqa: BLE001 -- the reading never costs a turn
        return texte, {}


def _rendre_les_adresses(texte: str, abris: dict[str, str]) -> str:
    for mot, passage in abris.items():
        texte = texte.replace(mot, passage)
    return texte


def _hors_epellation(detections: list, epellations: list) -> list:
    """Les villes trouvées AILLEURS que dans des lettres épelées.

    🔴 Sur le tour d'épellation que Q4 fabrique exprès, la vérification des
    communes lisait les lettres comme un nom de ville : « oui, rue Lavoira,
    L A V O I R A » faisait demander « êtes-vous à **Voires, dans le Doubs** ? »
    à un appelant de Creil dont la commune était déjà tranchée. Mesuré :
    **18 notes de commune sur les 136 cas** du corpus d'épellation — « g e o »
    devenait Gaillon, « bois » devenait Bois (Charente-Maritime).

    ⛔ Le défaut est antérieur à ce chantier, mais ce chantier **fabrique** ce
    tour : le motif se ferme des DEUX côtés ou il ne se ferme pas
    (contre-relecture n° 6).

    ⚠️ Une ville épelée EXPRÈS reste lue : « c'est à Beauvais, B E A U V A I S »
    garde sa détection, parce que « beauvais » n'apparaît pas dans « b e a u v
    a i s ». Seul ce qui est lu DANS les lettres est écarté.
    """
    if not epellations or not detections:
        return detections
    passages = [e.entendu.lower() for e in epellations]
    return [
        detection
        for detection in detections
        if not any((detection.entendu or "").lower() in passage for passage in passages)
    ]


def _commune_sure(lecture: LectureMessage, trace_communes: list | None) -> str | None:
    """The INSEE code of the town to search the street in, or None.

    🔑 **This turn first, then the earlier ones.** The street reader needs a
    commune, and your agents ask for the postal code and the town BEFORE the
    street (Q6): most of the time the town was settled at an earlier turn and
    is not repeated with the street. Reading only the current turn would leave
    the street unchecked on exactly the turns that carry one.

    ⛔ Only a town settled SURE counts: searching the streets of a town that is
    still "to confirm" would look for a street in the wrong commune.
    """
    for detection in lecture.detections:
        if detection.statut == SURE_COMMUNE and detection.lectures:
            return detection.lectures[0].commune.insee
    # The most recent settled town of the call, latest first.
    for entree in reversed(trace_communes or []):
        if not isinstance(entree, dict) or entree.get("statut") != "sure":
            continue
        retenue = entree.get("commune_retenue") or {}
        if insee := retenue.get("code_insee"):
            return insee
    return None


def _lire_voie(
    texte: str,
    insee: str,
    nom_commune: str | None,
    avec_sons: bool,
    autres_communes: tuple[str, ...] = (),
    est_une_commune=None,
) -> DetectionVoie | None:
    """The street verdict, or None when it could not be read. Never raises."""
    try:
        return analyser_voie(
            texte,
            base_voies.voies_de(insee),
            nom_commune,
            avec_sons=avec_sons,
            autres_communes=autres_communes,
            est_une_commune=est_une_commune,
        )
    except FileNotFoundError:
        # A department whose file is not in the image: the call goes on exactly
        # as before this module existed.
        logger.warning(f"[.mark] No street base for {insee}, street not checked")
    except Exception as erreur:  # noqa: BLE001 -- the call must go on
        logger.warning(f"[.mark] Street check failed, message kept as is: {type(erreur).__name__}")
    return None


def _lire(
    texte: str,
    adresse: AdresseEtablissement | None,
    trace_communes: list,
    conversion: bool,
    communes: bool,
    references: bool,
    etape_adresse: bool = True,
    trace_nombres: list | None = None,
    avec_sons: bool = True,
    voies: bool = False,
    epellation: bool = False,
    annoter: bool = True,
    termes_du_lexique: dict[str, str] | None = None,
    forces: bool = False,
    question_avant: str | None = None,
    avant_dans_le_tour: str = "",
    telephones: bool = False,
    noms_connus: tuple[str, ...] = (),
    ecartees: list | None = None,
):
    """Blocking: runs in a worker thread. Returns (text for the model, records...).

    Lot 1 du chantier postscriptum-et-communes (11/10) : fiche allumée, une commune lue
    sans signe de lieu dont les mots sont le nom de la personne (``noms_connus`` : le nom
    noté à la fiche ; ou le nom demandé, ou donné à ce tour) sort des détections ; elle
    est ajoutée à ``ecartees`` pour sa trace, jamais proposée ni mise à confirmer.

    Chantier correctifs-modules, lot 3 (fiche allumée, ``forces``) : chaque commune
    reçoit sa force (D4, ``communes.force``) d'après le tour entier
    (``avant_dans_le_tour`` : les morceaux du même tour déjà lus) et la dernière
    réplique de l'agent (``question_avant``).

    🔑 The order is the plan's (lot 5), and each step of it was bought:
    1. **spelling FIRST**, before the numbers — otherwise "deux T" becomes "2 T"
       and the spelling is lost;
    2. numbers, towns, then the street, which needs the town the analysis settled.
    The notes are glued in this order: towns, street, spelling, numbers.
    """
    epellations = lire_epellations(texte) if epellation else []
    # 🆕 courriel-dicte (Evan, 13/10 : « un module parfait qui ne rend pas défectueux nos
    # autres modules ») : une adresse lue est mise à l'abri des nombres, des communes et des
    # rues, puis rendue telle quelle. Sans cela, « evan arobase neuf point f r » arrivait
    # au modèle en « evan arobase 9 point f r » à côté d'une note qui disait ``neuf.fr``.
    texte, abris = _abriter_les_adresses(texte, epellations)
    # N1 (plan « le lexique », 26/09) : les nombres déjà écrits en chiffres par
    # la transcription, remis dans la forme que la lecture connaît (« 3500€ »,
    # « 14bis », « +33 6… », « 06.12.34.56.78 »). Sans conversion, le modèle
    # garde le texte tel qu'il est arrivé.
    arrive = texte
    texte = decoller_les_chiffres(texte)
    try:
        base = charger_base()
        magasin = base.coordonnees(adresse.code_insee) if adresse else None
        lecture = analyser_message(
            texte,
            base,
            magasin,
            trace_communes,
            etape_adresse=etape_adresse,
            trace_nombres=trace_nombres,
            avec_sons=avec_sons,
        )
    except Exception as erreur:  # noqa: BLE001
        # Without the list of communes (or its analysis), the numbers are still
        # written as digits: the fix of 2026-09-15 does not depend on the towns.
        logger.warning(
            f"[.mark] Town analysis failed, numbers read without it: {type(erreur).__name__}"
        )
        base = None
        lecture = LectureMessage(
            nombres=lecteur.lire_nombres(texte), detections=[], choix={}
        )

    if forces and base is not None:
        codes_dits = {
            cp for n in lecture.nombres if n.type == CODE_POSTAL for cp in n.lectures_cp
        }
        signe = signe_de_lieu(
            f"{avant_dans_le_tour} {texte}", question_avant, code_postal_dit=bool(codes_dits)
        )
        lecture = replace(
            lecture,
            detections=appliquer_la_force(
                lecture.detections,
                base,
                signe,
                codes_dits | lecteur._codes_retenus(trace_nombres),
            ),
        )
        gardees, sans_lieu_nom = ecarter_le_nom(
            lecture.detections, texte, question_avant, noms_connus
        )
        if sans_lieu_nom:
            lecture = replace(lecture, detections=gardees)
            if ecartees is not None:
                ecartees.extend(sans_lieu_nom)

    if telephones:
        # [.mark] l-agent-collegue, L7 (QD7): only at a step that collects a phone, with the
        # agent's « Check the data » on; the text written does not change.
        lecture = replace(lecture, nombres=lecteur.telephones_incomplets(lecture.nombres))

    lu = reecrire(texte, lecture.nombres, lecture.choix_cp) if conversion else arrive

    # 🔑 La rue est cherchée sur le texte APRÈS la conversion des nombres, et
    # l'épellation AVANT : chacun a besoin de l'autre forme. « c'est au six rue
    # Danton » ne laissait vérifier aucun numéro tant que « six » restait en
    # lettres, et la base écrit « Rue des 3 Ponts » quand l'appelant dit
    # « des trois ponts ».
    voie = None
    if voies and base is not None and (insee := _commune_sure(lecture, trace_communes)):
        commune = base.commune(insee)
        # Les autres villes entendues à ce tour : une ville dont le nom commence
        # par un type de voie (« Pont-Sainte-Maxence ») ancrait la phrase sur une
        # rue que personne n'avait nommée.
        # ⛔ Les villes TRANCHÉES seulement, jamais les candidates : la
        # vérification des communes propose Tende, Hatten et Andé sur le mot
        # « attendez ». Une candidate approchée servant de point de coupe
        # tronquerait un nom de rue réel, sans trace (contre-relecture du 22/09).
        autres = tuple(
            detection.entendu
            for detection in lecture.detections
            if detection.entendu and detection.statut == SURE_COMMUNE
        )
        voie = _lire_voie(
            # Lot 3 (run 869) : un tour arrivé en deux messages, la rue dans le
            # premier, la commune dans le second ; la rue se lit sur le tour entier.
            f"{avant_dans_le_tour} {lu}" if avant_dans_le_tour else lu,
            insee,
            commune.nom if commune else None,
            avec_sons,
            autres,
            # La liste nationale des communes, que cette étape a déjà chargée :
            # elle sert à reconnaître « à <ville> » même quand la ville n'est pas
            # celle de l'appelant.
            lambda mot: bool(base.par_nom.get(mot)),
        )
        if voie is not None and not voie.entendu:
            # Lot 3 : aucune rue dans la phrase, aucune trace (« Non, c'est bon. »
            # laissait une rue « introuvable » à chaque tour).
            voie = None
        if epellations and voie is not None and voie.statut != VOIE_SURE:
            # 🔴 LA boucle que Q4 interdit, fermée par le CODE et non par une
            # phrase. Q4 fabrique exprès le tour « rue introuvable → fais
            # épeler » ; au tour suivant l'appelant épelle, le lecteur de rue
            # analyse les lettres, n'y retrouve rien, et **redemande une
            # épellation**. Mesuré : « oui, rue Lavoira, L A V O I R A » ressortait
            # avec « « lavoira v o i r » ne correspond à aucune rue… fais épeler ».
            # ⛔ Une épellation lue sur ce tour EST la réponse : la note de rue se
            # tait, celle de l'épellation dit au modèle quoi noter.
            voie = None

    if not annoter:
        # D13 (fiche au fil de l'eau) : les modules ne parlent plus au modèle, ils
        # répondent à l'outil par leurs traces. La RÉÉCRITURE ci-dessus reste.
        return _rendre_les_adresses(lu, abris), lecture, base, voie, epellations
    if communes and base is not None:
        lu = mentionner(lu, _hors_epellation(lecture.detections, epellations), base)
    if voie is not None:
        lu = mentionner_voie(lu, voie)
    if epellations:
        lu = mentionner_epellations(lu, epellations, termes_du_lexique)
    if conversion:
        lu = mentionner_nombres(lu, lecture.nombres, avec_references=references)
    return _rendre_les_adresses(lu, abris), lecture, base, voie, epellations


async def lire_texte(
    texte: str,
    *,
    conversion: bool,
    verification: bool,
    langue_francaise: bool,
    adresse: AdresseEtablissement | None,
    noeud,
    consigner: Callable[..., None] | None,
    provisoire: bool = False,
    variables: tuple[str, ...] = VARIABLES_PAR_DEFAUT,
    avec_sons: bool = True,
    voies: bool = False,
    epellation: bool = False,
    variables_ref: tuple[str, ...] = VARIABLES_REFERENCE_PAR_DEFAUT,
    champs_fiche: tuple[str, ...] | None = None,
    message: object = None,
    variables_tel: tuple[str, ...] | None = None,
    termes_du_lexique: dict[str, str] | None = None,
    question_avant: str | None = None,
    avant_dans_le_tour: str = "",
    champs_nom: tuple[str, ...] = (),
) -> str:
    """``texte`` as the model must read it, or ``texte`` unchanged. Never raises.

    ``question_avant``: the agent's last line; ``avant_dans_le_tour``: the
    caller's earlier messages of the same turn (lot 3, record on only).

    ``message``: what identifies the caller's message (read again, it keeps its
    turn number).

    ``variables``: the agent's names of the variables that collect a town.

    🆕 T17 (plan lexique-metier): the note the trade vocabulary may have added
    is set aside and glued back untouched. Read along with the rest, the brand
    names it cites ("Deville", "Barbas") would be proposed as communes and the
    agent would say them out loud (fiche D of 2026-09-17).
    """
    appelant, mention_lexique = _separer_mention_lexique(texte)
    lu = await _lire_texte_de_lappelant(
        appelant,
        conversion=conversion,
        verification=verification,
        langue_francaise=langue_francaise,
        adresse=adresse,
        # D9: the ONE place where the record replaces the step for the triggers.
        noeud=etape_vue_par_la_fiche(noeud, champs_fiche),
        consigner=consigner,
        provisoire=provisoire,
        variables=variables,
        avec_sons=avec_sons,
        voies=voies,
        epellation=epellation,
        variables_ref=variables_ref,
        # D13 : fiche allumée, aucune note ; la réécriture des nombres reste.
        annoter=champs_fiche is None,
        # C2 (patch du banc) : fiche allumée, chaque trace porte le tour lu.
        marquer_le_tour=champs_fiche is not None,
        message=message,
        termes_du_lexique=termes_du_lexique,
        question_avant=question_avant,
        avant_dans_le_tour=avant_dans_le_tour,
        variables_tel=variables_tel,
        champs_nom=champs_nom,
    )
    return f"{lu} {mention_lexique}" if mention_lexique else lu


def _separer_mention_lexique(texte: str) -> tuple[str, str]:
    """(what the caller said, the trade vocabulary's note) -- the note is never read."""
    place = texte.find(MARQUE_LEXIQUE) if texte else -1
    return (texte, "") if place == -1 else (texte[:place].rstrip(), texte[place:])


async def _lire_texte_de_lappelant(
    texte: str,
    *,
    conversion: bool,
    verification: bool,
    langue_francaise: bool,
    adresse: AdresseEtablissement | None,
    noeud,
    consigner: Callable[..., None] | None,
    provisoire: bool = False,
    variables: tuple[str, ...] = VARIABLES_PAR_DEFAUT,
    avec_sons: bool = True,
    voies: bool = False,
    epellation: bool = False,
    variables_ref: tuple[str, ...] = VARIABLES_REFERENCE_PAR_DEFAUT,
    annoter: bool = True,
    marquer_le_tour: bool = False,
    message: object = None,
    termes_du_lexique: dict[str, str] | None = None,
    question_avant: str | None = None,
    avant_dans_le_tour: str = "",
    variables_tel: tuple[str, ...] | None = None,
    champs_nom: tuple[str, ...] = (),
) -> str:
    # C2 (patch du banc, 25/09) : le tour est compté AVANT toute sortie anticipée.
    # Un message lu sans trace reste un tour : sinon la trace sûre d'un tour
    # précédent passerait pour celle du dernier.
    tour = None
    nouveau_tour = getattr(consigner, "nouveau_tour", None)
    if marquer_le_tour and callable(nouveau_tour):
        try:
            tour = nouveau_tour(message)
        except Exception as erreur:  # noqa: BLE001 -- a record never costs a call
            logger.warning(f"[.mark] Caller turn not counted: {type(erreur).__name__}")
    try:
        if (
            not texte
            or commune_deja_mentionnee(texte)
            or nombres_deja_mentionnes(texte)
            or voie_deja_mentionnee(texte)
            or epellation_deja_mentionnee(texte)
        ):
            return texte
        etape_adresse = etape_concernee(noeud, variables)
        communes = verification and etape_adresse
        # Q7: the street check runs at the same steps as the town check, by the
        # same setting, and needs it — there is no street list without a commune.
        voies = voies and communes
        etape = _nom_etape(noeud)
        if not langue_francaise:
            # The reader is French only: the town check of 2026-09-16, unchanged.
            if not communes:
                return texte
            return await annoter_texte(
                texte,
                adresse,
                etape,
                (lambda e: consigner(e, CLE_TRACE)) if consigner else None,
                provisoire,
                avec_sons,
            )
        # ⚠️ ``epellation`` alone is enough to run: a caller spells a name at any
        # step (Q8), including when neither conversion nor the town check apply.
        if not conversion and not communes and not epellation:
            return texte
        lire_trace = getattr(consigner, "lire", None)
        trace_communes = lire_trace(CLE_TRACE) if callable(lire_trace) else []
        # V4 (plan voix-et-communes): a postal code said at an earlier turn.
        trace_nombres = lire_trace(CLE_TRACE_NOMBRES) if callable(lire_trace) else []
        ecartees: list = []
        lu, lecture, base, voie, epellations = await asyncio.to_thread(
            _lire,
            texte,
            adresse,
            trace_communes,
            conversion,
            communes,
            etape_reference(noeud, variables_ref),
            etape_adresse,
            trace_nombres,
            avec_sons,
            voies,
            epellation,
            annoter,
            termes_du_lexique,
            # D4 : la force des communes, fiche allumée seulement ; éteinte, rien ne change.
            marquer_le_tour,
            question_avant,
            avant_dans_le_tour if marquer_le_tour else "",
            # L7: None when the agent's « Check the data » is off (X2: nothing changes).
            telephones=bool(conversion and variables_tel and etape_concernee(noeud, variables_tel)),
            noms_connus=_noms_notes(consigner, champs_nom) if marquer_le_tour else (),
            ecartees=ecartees,
        )
        if consigner is not None:
            entrees: list[tuple[str, dict]] = []
            if communes:
                entrees += [
                    (CLE_TRACE, trace_de(d, base, etape)) for d in lecture.detections
                ]
                entrees += [
                    (CLE_TRACE_COMMUNES_ECARTEES, {**trace_de(d, base, etape), "motif": "nom"})
                    for d in ecartees
                ]
            if voie is not None:
                entrees.append((CLE_TRACE_VOIES, _trace_voie(voie, etape)))
            entrees += [
                (CLE_TRACE_EPELLATIONS, _trace_epellation(e, etape, termes_du_lexique))
                for e in epellations
            ]
            if conversion:
                entrees += [
                    (
                        CLE_TRACE_NOMBRES,
                        _trace_nombre(n, lecture.choix.get(n.debut), etape),
                    )
                    for n in lecture.nombres
                ]
            for cle, entree in entrees:
                try:
                    if provisoire:
                        # A provisional context may be followed by the real one:
                        # marked, so a bench does not count the reading twice.
                        entree["provisoire"] = True
                    if tour is not None:
                        entree["tour"] = tour
                    consigner(entree, cle)
                except Exception as erreur:  # noqa: BLE001
                    logger.warning(f"[.mark] Caller reading not recorded: {type(erreur).__name__}")
        return lu
    except Exception as erreur:  # noqa: BLE001 -- the call must go on
        logger.warning(f"[.mark] Caller reading failed, message kept as is: {type(erreur).__name__}")
        return texte


def _question_avant(messages: list, rang: int) -> str | None:
    """The agent's last line before the caller's turn that ends at ``rang``."""
    for message in reversed(messages[:rang]):
        if not isinstance(message, dict):
            continue
        if message.get("role") == "assistant" and isinstance(message.get("content"), str):
            return message["content"]
    return None


def _avant_dans_le_tour(messages: list, rang: int) -> str:
    """The caller's messages right before ``rang``, same turn (run 869: the street
    in the first one, the town in the second). A message carrying a note is left out."""
    morceaux: list[str] = []
    for message in reversed(messages[:rang]):
        if not (isinstance(message, dict) and message.get("role") == "user"):
            break
        contenu = message.get("content")
        if not isinstance(contenu, str) or MARQUE_LEXIQUE in contenu or any(
            deja(contenu)
            for deja in (
                commune_deja_mentionnee,
                nombres_deja_mentionnes,
                voie_deja_mentionnee,
                epellation_deja_mentionnee,
            )
        ):
            break
        morceaux.insert(0, contenu)
    return " ".join(morceaux)


class LectureAppelantProcessor(FrameProcessor):
    """Rewrites and annotates the caller's last message before the model reads it."""

    def __init__(
        self,
        *,
        conversion: bool,
        verification: bool,
        langue_francaise: bool,
        adresse: AdresseEtablissement | None,
        etape_courante: Callable[[], object],
        consigner: Callable[..., None] | None = None,
        variables: tuple[str, ...] = VARIABLES_PAR_DEFAUT,
        avec_sons: bool = True,
        voies: bool = False,
        epellation: bool = False,
        variables_ref: tuple[str, ...] = VARIABLES_REFERENCE_PAR_DEFAUT,
        champs_fiche: tuple[str, ...] | None = None,
        termes_du_lexique: dict[str, str] | None = None,
        variables_tel: tuple[str, ...] | None = None,
        champs_nom: tuple[str, ...] = (),
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._champs_nom = champs_nom
        self._variables_tel = variables_tel
        self._termes_du_lexique = termes_du_lexique
        self._variables_ref = variables_ref
        self._champs_fiche = champs_fiche
        self._variables = variables
        self._avec_sons = avec_sons
        self._voies = voies
        self._epellation = epellation
        self._conversion = conversion
        self._verification = verification
        self._langue_francaise = langue_francaise
        self._adresse = adresse
        self._etape_courante = etape_courante
        self._consigner = consigner
        # (id, content) of messages already examined: a context is sent to the
        # model again after a tool call, and must not be read again.
        self._examines: set[tuple[int, str]] = set()

    async def _precharger(self):
        try:
            await obtenir_base()
            # The pronunciation engine too: its first start (about 650 ms) would
            # otherwise delay the first address turn of the call (review of 2026-09-17).
            await asyncio.to_thread(precharger_sons)
            if self._voies:
                # 🔴 Says ONCE whether the street base is actually in the image.
                # Without it, a production with no files looks exactly like a
                # production where no caller ever names a known street.
                await asyncio.to_thread(base_voies.journaliser_etat)
        except Exception as erreur:  # noqa: BLE001
            logger.warning(f"[.mark] List of communes not preloaded: {type(erreur).__name__}")

    async def _lire_contexte(self, frame: LLMContextFrame):
        messages = frame.context.messages
        for rang in range(len(messages) - 1, -1, -1):
            message = messages[rang]
            if isinstance(message, dict) and message.get("role") == "user":
                break
        else:
            return
        contenu = message.get("content")
        if not isinstance(contenu, str):
            return
        # Lot 4 d'orchestrateur-trois-cerveaux : le résultat du travail de fond, écrit par le
        # code, n'est pas une parole de l'appelant : ni nombres ni communes à y lire.
        from api.services.groupe.passations import est_un_resultat_de_travail

        if est_un_resultat_de_travail(message):
            return
        cle = (id(message), contenu)
        if cle in self._examines:
            return
        lu = await lire_texte(
            contenu,
            conversion=self._conversion,
            verification=self._verification,
            langue_francaise=self._langue_francaise,
            adresse=self._adresse,
            noeud=self._etape_courante(),
            consigner=self._consigner,
            provisoire=frame.speculation,
            variables=self._variables,
            avec_sons=self._avec_sons,
            voies=self._voies,
            epellation=self._epellation,
            variables_ref=self._variables_ref,
            champs_fiche=self._champs_fiche,
            message=cle,
            termes_du_lexique=self._termes_du_lexique,
            question_avant=_question_avant(messages, rang),
            avant_dans_le_tour=_avant_dans_le_tour(messages, rang),
            variables_tel=self._variables_tel,
            champs_nom=self._champs_nom,
        )
        # Marked AFTER the reading: an interruption that cancels this task
        # during the await leaves the message unmarked, so the next context
        # that carries it is read again (review of 2026-09-16).
        self._examines.add(cle)
        if lu != contenu:
            message["content"] = lu
            self._examines.add((id(message), lu))

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, StartFrame):
            # Read the list before the first turn needs it, off the loop.
            self.create_task(self._precharger())
        elif (
            isinstance(frame, LLMContextFrame)
            and direction == FrameDirection.DOWNSTREAM
        ):
            try:
                await self._lire_contexte(frame)
            except Exception as erreur:  # noqa: BLE001 -- the call must go on
                logger.warning(
                    f"[.mark] Caller reading failed, context kept as is: {type(erreur).__name__}"
                )
        await self.push_frame(frame, direction)


def creer_lecture_appelant(
    run_configs: dict | None,
    stt_config,
    adresse: AdresseEtablissement | None,
    etape_courante: Callable[[], object],
    consigner: Callable[..., None] | None = None,
    lexique=None,
) -> LectureAppelantProcessor | None:
    """The step for this agent, or ``None`` when both switches are off (T3).

    ``lexique``: the call's trade vocabulary, so that spelled letters that are
    one of its terms are said to be that term (Q6)."""
    conversion = conversion_allumee(run_configs)
    verification = interrupteur_allume(run_configs)
    epellation = epellation_allumee(run_configs)
    # ⚠️ The spelling reader alone justifies the step: a caller spells a name
    # at any step (Q8), with or without the two older switches.
    if not conversion and not verification and not epellation:
        return None
    return LectureAppelantProcessor(
        conversion=conversion,
        verification=verification,
        langue_francaise=langue_agent_francaise(stt_config),
        adresse=adresse,
        etape_courante=etape_courante,
        consigner=consigner,
        variables=variables_commune(run_configs),
        avec_sons=sons_allumes(run_configs),
        voies=voies_allumees(run_configs),
        epellation=epellation,
        variables_ref=variables_reference(run_configs),
        champs_fiche=champs_de_la_fiche(run_configs),
        termes_du_lexique=formes_des_termes(lexique),
        variables_tel=_variables_tel(run_configs),
        champs_nom=champs_de_nom_de_la_fiche(run_configs),
    )


def _variables_tel(run_configs: dict | None) -> tuple[str, ...] | None:
    """L7: the agent's phone fields when « Check the data » is on, else None (off, X2)."""
    from api.services.fiche.reconnaissance import controle_allume, noms

    return noms(run_configs, "telephone") if controle_allume(run_configs) else None


async def lire_message_tape(
    texte: str,
    run_configs: dict | None,
    stt_config,
    adresse: AdresseEtablissement | None,
    noeud,
    consigner: Callable[..., None] | None,
    lexique=None,
    question_avant: str | None = None,
) -> str:
    """R5, keyboard bench: the typed message, read like a call's. Never raises.

    ``question_avant`` (lot 1, 11/10) : la dernière réplique de l'agent, comme au téléphone ;
    sans elle, le clavier ne voyait ni la question d'adresse ni celle du nom."""
    try:
        return await lire_texte(
            texte,
            conversion=conversion_allumee(run_configs),
            verification=interrupteur_allume(run_configs),
            langue_francaise=langue_agent_francaise(stt_config),
            adresse=adresse,
            noeud=noeud,
            consigner=consigner,
            variables=variables_commune(run_configs),
            avec_sons=sons_allumes(run_configs),
            voies=voies_allumees(run_configs),
            epellation=epellation_allumee(run_configs),
            variables_ref=variables_reference(run_configs),
            champs_fiche=champs_de_la_fiche(run_configs),
            termes_du_lexique=formes_des_termes(lexique),
            variables_tel=_variables_tel(run_configs),
            question_avant=question_avant,
            champs_nom=champs_de_nom_de_la_fiche(run_configs),
        )
    except Exception as erreur:  # noqa: BLE001
        logger.warning(
            f"[.mark] Caller reading failed on the keyboard, message kept: {type(erreur).__name__}"
        )
        return texte
