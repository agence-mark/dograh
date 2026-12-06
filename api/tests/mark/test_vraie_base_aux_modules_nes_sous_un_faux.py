"""[.mark] Un module importé pendant qu'un test remplace ``api.db.db_client`` ne garde pas le faux après le test (instable u8, 07/12).

Cause : ``monkeypatch.setattr("api.db.db_client", faux)`` puis premier import d'un module qui fait ``from api.db import db_client`` :
le module lie le faux, et le monkeypatch, qui rend « ce qu'il a trouvé » dans ce module, lui laisse le faux pour tous les tests suivants.
Garde : la fixture automatique de ``conftest.py`` rend la vraie base aux modules nés pendant le test.
"""

import importlib
import sys
import types

from api.tests.mark.conftest import rendre_la_vraie_base_aux_modules_nes_pendant_un_test


def test_un_module_ne_pendant_un_faux_retrouve_la_vraie_base(monkeypatch):
    from api import db as paquet_db

    reel = paquet_db.db_client
    avant = set(sys.modules)
    monkeypatch.setattr("api.db.db_client", object())  # le faux d'un test
    nom = "api._module_fictif_ne_sous_un_faux"
    module = types.ModuleType(nom)
    module.db_client = paquet_db.db_client  # ce que fait « from api.db import db_client » à un premier import
    sys.modules[nom] = module
    try:
        assert module.db_client is not reel
        assert rendre_la_vraie_base_aux_modules_nes_pendant_un_test(avant, reel) == [nom]
        assert module.db_client is reel
    finally:
        sys.modules.pop(nom, None)


def test_un_module_deja_la_n_est_pas_touche(monkeypatch):
    """Ce qui existait avant le test reste à la charge de ``monkeypatch`` (il le défait lui-même)."""
    from api import db as paquet_db

    reel = paquet_db.db_client
    existant = importlib.import_module("api.services.tests_rejouables.creation")
    avant = set(sys.modules)
    faux = object()
    monkeypatch.setattr(existant, "db_client", faux)
    assert rendre_la_vraie_base_aux_modules_nes_pendant_un_test(avant, reel) == []
    assert existant.db_client is faux
