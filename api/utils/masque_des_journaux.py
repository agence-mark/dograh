"""Ce qui ne doit jamais sortir en clair des journaux techniques : le numéro de l'appelant et le jeton du flux audio.

Le numéro est gardé en entier dans la base et dans le portail du restaurateur ; seuls les
journaux le masquent (décision d'Evan, 23/11, point 1 de Tiao). On garde les deux derniers
chiffres : de quoi relier deux lignes d'un même appel, jamais de quoi rappeler la personne.
L'appel se retrouve par son identifiant (appel, canal ou exécution), écrit sur la même ligne.
"""

import logging
import re
import traceback

_CHIFFRES = re.compile(r"\d")
_JETON_DU_FLUX = re.compile(r"(/telephony/ws/\d+/\d+/\d+/)[^\s\"?/]+")
# D1-25 : le jeton de l'imprimante CloudPRNT est la seule garde de sa route : il est dans le chemin de chaque interrogation
_JETON_DE_L_IMPRIMANTE = re.compile(r"(/restauration/imprimante/)[^\s\"?/]+")
_JETON_EN_REQUETE =re.compile(r"(token=)[^\s\"'&<>]+")


# Un numéro écrit dans une phrase : international (``+33 6 12 34 56 78``, ``0033612345678``) ou national français (``06 12 34 56 78``, ``06.12.34.56.78``).
_NUMERO_DANS_UN_TEXTE = re.compile(r"(?<![\w.+])(?:(?:\+|00)\d{8,15}|(?:\+|00)\d{1,3}(?:[ .-]\d{1,3}){3,6}|0\d(?:[ .-]?\d{2}){4})(?![\w])")


def masquer_numero(numero: object, gardes: int = 2) -> str:
    """``+33612345678`` devient ``***78``. Vide ou inconnu : rendu tel quel, sans chiffre à cacher. La seule fonction de masquage d'un numéro."""
    texte = "" if numero is None else str(numero)
    chiffres = _CHIFFRES.findall(texte)
    if not chiffres:
        return texte
    return "***" + "".join(chiffres[-gardes:])


def masquer_les_numeros(texte: str) -> str:
    """Tout numéro de téléphone d'une phrase de journal devient ``***78`` : le masque ne dépend plus de qui écrit la ligne."""
    return _NUMERO_DANS_UN_TEXTE.sub(lambda m: masquer_numero(m.group(0)), texte)


def _bloc(genre: object, trace: object) -> str:
    """Un maillon : les cadres de sa pile puis le TYPE seul."""
    cadres = "".join(traceback.format_tb(trace)) if trace is not None else ""
    entete = "Traceback (most recent call last):\n" + cadres if cadres else ""
    return entete + getattr(genre, "__name__", str(genre)) + "\n"


def _blocs_de_l_exception(valeur: BaseException, pile: object, vus: set[int]) -> list[str]:
    """Du plus ancien au plus récent : la chaîne (``__cause__``, ``__context__``), puis, pour un ``ExceptionGroup``, chaque sous-erreur avec ses propres cadres."""
    maillons: list[tuple[BaseException, object]] = []
    courant, tb = valeur, pile
    while courant is not None and id(courant) not in vus:
        vus.add(id(courant))
        maillons.append((courant, tb))
        courant, tb = (courant.__cause__ or courant.__context__), getattr(courant.__cause__ or courant.__context__, "__traceback__", None)
    blocs: list[str] = []
    for erreur, trace in reversed(maillons):
        blocs.append(_bloc(type(erreur), trace))
        for sous in getattr(erreur, "exceptions", ()) if isinstance(erreur, BaseExceptionGroup) else ():
            blocs.extend(_blocs_de_l_exception(sous, sous.__traceback__, vus))
    return blocs


def masquer_l_exception(type_: object, valeur: object, pile: object) -> str:
    """L'exception d'une ligne de journal (R-EV6) : la PILE (fichier, ligne, fonction, code de chaque cadre) et le TYPE seul de chaque exception, jamais le message ni les arguments.

    Le message d'une erreur peut citer ce qu'un client a dicté (le ``DETAIL`` d'asyncpg cite la ligne en cause) : il ne sort donc pas. La chaîne (``__cause__``, ``__context__``)
    est suivie, type seul et cadres pour chacune ; les numéros et jetons que le code d'un cadre citerait restent masqués.
    """
    morceaux = _blocs_de_l_exception(valeur, pile, set()) if valeur is not None else []
    if not morceaux:
        morceaux = [_bloc(type_, pile)]
    return masquer_jeton_du_flux(masquer_les_numeros("\n".join(morceaux)))


def masquer_jeton_du_flux(texte: str) -> str:
    """Le jeton du flux audio d'un appel, dans le chemin d'une adresse (``.../ws/1/2/3/<jeton>``) ou en requête (``?token=``)."""
    return _JETON_EN_REQUETE.sub(r"\1***", _JETON_DE_L_IMPRIMANTE.sub(r"\1***", _JETON_DU_FLUX.sub(r"\1***", texte)))


class MasquerLeJetonDuFlux(logging.Filter):
    """Pour les journaux d'accès d'uvicorn, qui écrivent le chemin complet du flux audio (et parfois un numéro)."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        masque = masquer_les_numeros(masquer_jeton_du_flux(message))
        if masque != message:
            record.msg, record.args = masque, ()
        if record.exc_info and record.exc_info[0] is not None:
            record.exc_text, record.exc_info = masquer_l_exception(*record.exc_info), None
        return True


def _vider_les_cadres(pile: object) -> None:
    """Les cadres gardent fichier, ligne, fonction et code source ; leurs variables locales (``vars``) partent."""
    if isinstance(pile, dict):
        for cadre in pile.get("frames") or []:
            if isinstance(cadre, dict):
                cadre.pop("vars", None)


_TYPE_D_ERREUR_EN_TETE = re.compile(r"^([\w.]*(?:Error|Exception|Exit|Interrupt|Warning|Group))\b")
_CADRE = re.compile(r'^  File "')
_ENCHAINEMENT = ("The above exception was the direct cause", "During handling of the above exception", "Traceback (most recent call last):")


def _lignes_de_pile(lignes: list[str]) -> list[str]:
    """Les lignes qui peuvent sortir ; la ligne de code n'est gardée que juste après un cadre ``File`` (4 espaces), jamais en suite d'un message."""
    gardees: list[str] = []
    apres_un_cadre = False
    for ligne in lignes:
        if _CADRE.match(ligne):
            gardees.append(ligne)
            apres_un_cadre = True
        elif apres_un_cadre and ligne.startswith(("    ", chr(9))) and not ligne.lstrip().startswith(("->", "~", "^")):
            gardees.append(ligne)
            apres_un_cadre = False
        else:
            apres_un_cadre = False
            type_ = _TYPE_D_ERREUR_EN_TETE.match(ligne)
            if ligne.startswith(_ENCHAINEMENT):
                gardees.append(ligne)
            elif type_:
                gardees.append(type_.group(1))
    return gardees


def _texte_de_journal_sans_donnee(texte: object) -> str:
    """Ce qui peut sortir d'un message de journal : la ligne ``[.mark]`` et la pile (``Traceback`` et la suite). Dans la pile, le filtre central a déjà tout réduit aux cadres et aux types ;
    elle est relue ici ligne à ligne (défense en profondeur, un journal de loguru non filtré porte le message et les variables). Tout autre texte (une ligne de l'amont) est retiré."""
    texte = texte if isinstance(texte, str) else ""
    avant, trouve, pile = texte.partition("Traceback (most recent call last):")
    morceaux = [ligne for ligne in avant.splitlines() if "[.mark]" in ligne]
    if trouve:
        morceaux += _lignes_de_pile((trouve + pile).splitlines())
    return masquer_jeton_du_flux(masquer_les_numeros(chr(10).join(morceaux))) or "[retiré : journal]"


# Ce qui authentifie ou localise l'appelant : retiré de la requête avant l'envoi, casse et tiret/souligné ignorés (le SDK, avec ``send_default_pii``, laisse tout passer).
_ENTETES_RETIRES = frozenset({"authorization", "proxy_authorization", "cookie", "set_cookie", "x_api_key", "x_access_token", "x_forwarded_for", "x_real_ip", "forwarded"})


def _entete_a_retirer(nom: object) -> bool:
    return str(nom).lower().replace("-", "_") in _ENTETES_RETIRES


def avant_envoi_sentry(evenement: dict, indice: object = None) -> dict:
    """``before_send`` de Sentry (R-EV6) : l'événement garde le TYPE de l'erreur et ses CADRES, jamais le message, les valeurs ni les variables locales.

    Retirés : la valeur de chaque exception, le texte du journal (``logentry`` ne garde que la pile déjà masquée et la ligne ``[.mark]``), ``message``, les variables de chaque cadre, ``extra``, le texte et les données des
    fils d'Ariane (un journal y est recopié en entier), le corps et les cookies de la requête. Même règle que ``masquer_l_exception`` pour les journaux locaux.
    """
    for valeur in (evenement.get("exception") or {}).get("values") or []:
        if isinstance(valeur, dict):
            valeur.pop("value", None)
            _vider_les_cadres(valeur.get("stacktrace"))
    for fil in (evenement.get("threads") or {}).get("values") or []:
        if isinstance(fil, dict):
            _vider_les_cadres(fil.get("stacktrace"))
    _vider_les_cadres(evenement.get("stacktrace"))
    evenement.pop("message", None)
    evenement.pop("extra", None)
    if "logentry" in evenement:
        entree = evenement["logentry"]
        evenement["logentry"] = {"message": _texte_de_journal_sans_donnee(entree.get("message") if isinstance(entree, dict) else None)}
    for miette in (evenement.get("breadcrumbs") or {}).get("values") or []:
        if isinstance(miette, dict):
            miette.pop("message", None)
            miette.pop("data", None)
    requete = evenement.get("request")
    if isinstance(requete, dict):
        requete.pop("data", None)
        requete.pop("cookies", None)
        requete.pop("env", None)  # REMOTE_ADDR et le reste de l'environnement du serveur
        if isinstance(requete.get("headers"), dict):
            requete["headers"] = {cle: valeur for cle, valeur in requete["headers"].items() if not _entete_a_retirer(cle)}
        for cle in ("url", "query_string"):
            if isinstance(requete.get(cle), str):
                requete[cle] = masquer_jeton_du_flux(requete[cle])
    if isinstance(evenement.get("user"), dict):
        evenement["user"].pop("ip_address", None)
    return evenement
