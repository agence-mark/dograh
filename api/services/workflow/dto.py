from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from api.schemas.answer_supervisor import DEFAULT_LISTENING_WINDOW_SECONDS
from api.services.integrations import (
    all_packages,
)
from api.services.integrations import (
    get_node_data_model as get_integration_node_data_model,
)
from api.services.workflow.node_data import BaseNodeData
from api.services.workflow.node_specs._base import (
    DisplayOptions,
    GraphConstraints,
    NodeCategory,
    NodeExample,
    PropertyOption,
    PropertyType,
)
from api.services.workflow.node_specs.constants import DEFAULT_QA_SYSTEM_PROMPT
from api.services.workflow.node_specs.model_spec import node_spec, spec_field


class NodeType(str, Enum):
    startNode = "startCall"
    endNode = "endCall"
    agentNode = "agentNode"
    globalNode = "globalNode"
    trigger = "trigger"
    webhook = "webhook"
    qa = "qa"


class Position(BaseModel):
    x: float
    y: float


class VariableType(str, Enum):
    string = "string"
    number = "number"
    boolean = "boolean"


class PreCallFetchMode(str, Enum):
    disabled = "disabled"
    always = "always"
    inbound = "inbound"
    outbound = "outbound"


class ExtractionVariableDTO(BaseModel):
    name: str = spec_field(
        ...,
        min_length=1,
        ui_type=PropertyType.string,
        display_name="Variable Name",
        description="snake_case identifier used downstream.",
        required=True,
    )
    type: VariableType = spec_field(
        ...,
        display_name="Type",
        description="Data type of the extracted value.",
        required=True,
        options=[
            PropertyOption(value="string", label="String"),
            PropertyOption(value="number", label="Number"),
            PropertyOption(value="boolean", label="Boolean"),
        ],
        spec_default="string",
    )
    prompt: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Extraction Hint",
        description="Per-variable hint describing what to look for.",
        editor="textarea",
    )


class CustomHeaderDTO(BaseModel):
    key: str = spec_field(
        ...,
        ui_type=PropertyType.string,
        display_name="Header Name",
        description="HTTP header name (e.g., 'X-Source').",
        required=True,
    )
    value: str = spec_field(
        ...,
        ui_type=PropertyType.string,
        display_name="Header Value",
        description="Header value (supports {{template_variables}}).",
        required=True,
    )


# ─────────────────────────────────────────────────────────────────────────
# Per-type node data classes.
#
# Shared fields live on `BaseNodeData` in a neutral module so both core and
# integration nodes can inherit the same workflow contract. Per-type classes
# then add only the mixins they need so mistyped fields raise at validation
# time and downstream consumers get accurate types.
# ─────────────────────────────────────────────────────────────────────────


class _PromptedNodeDataMixin(BaseModel):
    prompt: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.mention_textarea,
        display_name="Prompt",
        description="System prompt for this node. Supports {{template_variables}}.",
        required=True,
        min_length=1,
    )
    allow_interrupt: bool = spec_field(
        default=False,
        ui_type=PropertyType.boolean,
        display_name="Allow Interruption",
        description="When true, the user can interrupt the agent mid-utterance.",
    )
    add_global_prompt: bool = spec_field(
        default=True,
        ui_type=PropertyType.boolean,
        display_name="Add Global Prompt",
        description=(
            "When true and a Global node exists, prepends the global prompt to this "
            "node's prompt at runtime."
        ),
    )


class _PremiereRepliqueNodeDataMixin(BaseModel):
    # [.mark] Plan porte-parlee, D2 : ce que l'étape dit en premier quand une porte
    # y mène. Lu seulement quand l'agent prend ses portes dans la réponse ; vide =
    # absent. Pas de vocabulaire métier dans le code : c'est un champ de l'écran.
    premiere_replique: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.mention_textarea,
        display_name="First reply",
        description=(
            "What the agent says first when it arrives at this step. Used only "
            'when "Transitions in the reply" is on. Supports {{template_variables}}.'
        ),
        max_length=4000,
    )


class _RetourAuPrincipalNodeDataMixin(BaseModel):
    # [.mark] Chantier agents-specialises (lot 2, A1) : l'étape de retour d'un agent
    # spécialisé. À l'arrivée, le code rend l'appel à l'agent principal du groupe
    # (``agent_principal_id`` dans les réglages de l'agent). Hors du formulaire
    # généré : la case de l'écran vient au lot 12. Faux = comportement d'avant.
    retour_au_principal: bool = spec_field(
        default=False,
        spec_exclude=True,
        description=(
            "When true, arriving at this step hands the call back to the group's "
            "main agent, by code, before any model turn."
        ),
    )


class _EtapeDeRetourNodeDataMixin(BaseModel):
    # [.mark] Lot 2 d'orchestrateur-trois-cerveaux (D1) : l'étape de l'agent principal où le code
    # ramène l'appel quand un collègue rend la main. Elle n'a aucune arête entrante (elle est choisie
    # par le code, pas par une porte) et porte, à l'arrivée, la note de retour écrite par le code.
    # Hors du formulaire généré (la case est celle du graphe). Faux = comportement d'avant.
    etape_de_retour: bool = spec_field(
        default=False,
        spec_exclude=True,
        description=(
            "When true, this step receives the call when a group's specialist hands it "
            "back, chosen by code, with a note of what was done."
        ),
    )


class _VersionDuGabaritNodeDataMixin(BaseModel):
    # [.mark] T49 : la version du gabarit qui a écrit ce nœud, posée par l'installation et portée par la diffusion. Lue au
    # chargement des outils du nœud (schéma, textes d'état, barrière). Hors du formulaire généré. Vide = la version courante.
    gabarit_version: Optional[int] = spec_field(
        default=None,
        spec_exclude=True,
        description=(
            "The version of the template that wrote this step. Empty: the current version."
        ),
    )


class _TravailDeFondNodeDataMixin(BaseModel):
    # [.mark] Chantier modules-et-cerveaux (lot 5, M3) : le cerveau de fond s'allume par étape.
    # L'outil « confier » n'est offert qu'aux étapes cochées d'un agent dont le travail en
    # arrière-plan est allumé (Briques). Hors du formulaire généré : la case vit dans le panneau
    # de l'étape. Faux = l'outil n'est pas offert à cette étape.
    travail_de_fond: bool = spec_field(
        default=False,
        spec_exclude=True,
        description=(
            "When true and the agent's background work is on, this step offers the tool "
            "that hands a task to the background model."
        ),
    )


class _VeriteDesActionsNodeDataMixin(BaseModel):
    # [.mark] Lot 5 de correctifs-apres-banc-commun (K7, V4, D-3) : la case « vérité des actions » de l'étape.
    # Une réservation avec une date que la recherche n'a pas donnée est refusée, une réplique qui dit une date, un
    # jour faux ou une action sans outil est retenue puis relancée une fois, une réservation identique déjà
    # confirmée rend son résultat sans rappeler l'outil. Lot 11 (F-2) : vide = allumée seulement sur une étape qui
    # ÉCRIT (elle confie au fond, ou porte une action d'écriture ou d'annulation) ; ``true`` l'allume ailleurs,
    # ``false`` l'éteint. Hors du formulaire généré : la case vit dans le panneau de l'étape.
    verite_des_actions: Optional[bool] = spec_field(
        default=None,
        spec_exclude=True,
        description=(
            "Empty: on only when this step writes (background work, a booking or a cancelling "
            "tool). True turns it on, false turns it off. On: a booking with a date the search "
            "never gave is refused, a reply that states a date, a wrong weekday or a done action "
            "with no tool result is held back and retried once, and an identical confirmed "
            "booking returns its known result."
        ),
    )


# [.mark] Lot 6 de correctifs-apres-banc-commun (K8, D-4) : les quatre façons de déclencher l'outil d'action d'une étape.
POSITIONS_DE_DECLENCHEMENT = ("libre", "relance", "obligatoire", "automatique")


class _DeclenchementNodeDataMixin(BaseModel):
    # Menu « Déclenchement de l'action » de l'étape. Vide ou « libre » = comportement d'avant (le modèle appelle
    # l'outil quand il veut). « relance » : une réplique sans question ni appel, alors que tout est prêt, est
    # retenue et le modèle est relancé une fois avec l'appel obligatoire. « obligatoire » : le tour part avec
    # l'appel obligatoire. « automatique » : le code lance lui-même le travail de fond, avec ``demande_type``.
    # Hors du formulaire généré : le menu vit dans le panneau de l'étape.
    declenchement_de_l_action: Optional[str] = spec_field(
        default=None,
        spec_exclude=True,
        description=(
            "How this step's action tool is triggered: free (default, the model decides), "
            "retry (a reply with no question and no call, once everything is ready, is held back "
            "and the model is asked again once with the call forced), forced (the turn is sent "
            "with the call forced), automatic (the code starts the background work itself)."
        ),
    )
    demande_type: Optional[str] = spec_field(
        default=None,
        spec_exclude=True,
        max_length=4000,
        description=(
            "Automatic trigger only: the request handed to the background work, with "
            "{{field}} replaced by the value of that field of the call record."
        ),
    )

    @field_validator("declenchement_de_l_action")
    @classmethod
    def _declenchement_connu(cls, valeur: Optional[str]) -> Optional[str]:
        if valeur is None or valeur in POSITIONS_DE_DECLENCHEMENT:
            return valeur
        raise ValueError(f"declenchement_de_l_action must be one of {POSITIONS_DE_DECLENCHEMENT}")


class ConditionDeChampDTO(BaseModel):
    """[.mark] Lot 7 de correctifs-apres-banc-commun (D-8) : « ce champ de l'étape n'est attendu que si… ». La
    condition a la forme de celles des fins figées : un champ de la fiche, rempli, ou qui vaut une valeur."""

    champ: str = spec_field(
        ...,
        min_length=1,
        ui_type=PropertyType.string,
        display_name="Step field",
        description="The field of the step's list this condition applies to.",
        required=True,
    )
    si: str = spec_field(
        ...,
        min_length=1,
        ui_type=PropertyType.string,
        display_name="Record field",
        description="Name of the field of the call record the condition reads.",
        required=True,
    )
    vaut: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Equals",
        description="The value that field must hold. Empty: it only has to be filled.",
    )


# [.mark] passages-fiables (lots A et B) : qui décide du passage d'une étape à l'autre.
QUI_DECIDE_DU_PASSAGE = ("agent", "collecte", "choix", "libre")
MOMENTS_DU_PASSAGE = ("apres_la_reponse", "attendre_le_dernier_champ", "attendre_a_chaque_tour")


class _PassageNodeDataMixin(BaseModel):
    # Hors de ``agent`` (le défaut, comportement d'avant), le code lit les conditions des portes sur la fiche à la fin de
    # chaque réponse de l'agent, et passe lui-même quand l'une est vraie ; l'arbitre (un petit modèle séparé) décide
    # pour le flou. Vide = absent du JSON de l'agent.
    qui_decide_du_passage: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.options,
        display_name="Who decides the transition",
        description=(
            "Agent (default): the model alone takes the exits. Collection: the code takes the first exit "
            "once every field of the step is gathered. Choice: the code takes the exit whose condition on the "
            "record holds, else the arbiter chooses. Free: the agent leads, the arbiter is the safety net."
        ),
        options=[
            PropertyOption(value="agent", label="Agent (as before)"),
            PropertyOption(value="collecte", label="Collection (the record decides)"),
            PropertyOption(value="choix", label="Choice (a rule, else the arbiter)"),
            PropertyOption(value="libre", label="Free (agent, arbiter as safety net)"),
        ],
    )
    moment_du_passage: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.options,
        display_name="Transition timing",
        description=(
            "After the reply (default): the code passes once the agent has answered. Wait for the last field: when "
            "a single field is missing, the request waits (briefly) for the clerk to read the caller's last words, "
            "and the next step speaks at once. Wait at every turn (collection steps): the request always waits "
            "(briefly) for the clerk, so the record shown to the agent holds what the caller just said."
        ),
        options=[
            PropertyOption(value="apres_la_reponse", label="After the reply"),
            PropertyOption(value="attendre_le_dernier_champ", label="Wait for the last field"),
            PropertyOption(value="attendre_a_chaque_tour", label="Wait at every turn"),
        ],
    )
    delai_du_passage: Optional[float] = spec_field(
        default=None,
        ui_type=PropertyType.number,
        display_name="Longest wait before the reply (seconds)",
        description=(
            "How long the agent's reply may wait for the clerk (Wait for the last field) or for the arbiter, before "
            "it leaves without them. Default 1.5."
        ),
        min_value=0.0,
        max_value=10.0,
    )
    arbitre: Optional[bool] = spec_field(
        default=None,
        ui_type=PropertyType.boolean,
        display_name="Arbiter",
        description=(
            "A separate small model, asked as the caller finishes speaking, which exit (if any) their words call "
            "for. The agent's reply waits for it (bounded); when it is sure, the next step answers at once. Empty: "
            "off, except on a Choice or Free step."
        ),
    )
    seuil_de_l_arbitre: Optional[float] = spec_field(
        default=None,
        ui_type=PropertyType.number,
        display_name="Arbiter confidence threshold",
        description="Lowest confidence at which the arbiter's choice is taken (0 to 1). Default 0.8.",
        min_value=0.0,
        max_value=1.0,
    )
    # [.mark] Builder partie 3, lot P (P3) : une passe de moins. Éteint par défaut (vide = comportement d'avant).
    passation_par_le_code: Optional[bool] = spec_field(
        default=None,
        ui_type=PropertyType.boolean,
        display_name="Hand over by the code on arrival",
        description=(
            "When the call arrives on this step (an exit taken on the record, or written by the agent) and the step "
            "carries a single hand-over to a colleague, the code hands the call over at once, with the tool's "
            "announcement, instead of asking the agent's model one more time. Off by default."
        ),
    )

    @field_validator("delai_du_passage")
    @classmethod
    def _delai_borne(cls, valeur: Optional[float]) -> Optional[float]:
        if valeur is None or 0.0 <= valeur <= 10.0:
            return valeur
        raise ValueError("delai_du_passage must be between 0 and 10 seconds")

    @field_validator("seuil_de_l_arbitre")
    @classmethod
    def _seuil_borne(cls, valeur: Optional[float]) -> Optional[float]:
        if valeur is None or 0.0 <= valeur <= 1.0:
            return valeur
        raise ValueError("seuil_de_l_arbitre must be between 0 and 1")

    @field_validator("qui_decide_du_passage")
    @classmethod
    def _qui_decide_connu(cls, valeur: Optional[str]) -> Optional[str]:
        if valeur in (None, "") or valeur in QUI_DECIDE_DU_PASSAGE:
            return valeur or None
        raise ValueError(f"qui_decide_du_passage must be one of {QUI_DECIDE_DU_PASSAGE}")

    @field_validator("moment_du_passage")
    @classmethod
    def _moment_connu(cls, valeur: Optional[str]) -> Optional[str]:
        if valeur in (None, "") or valeur in MOMENTS_DU_PASSAGE:
            return valeur or None
        raise ValueError(f"moment_du_passage must be one of {MOMENTS_DU_PASSAGE}")


class RegleDePorteDTO(BaseModel):
    """[.mark] Partie 3, sous-lot 21 : une règle de la condition d'une porte (source, champ, comparaison, valeur). Les
    listes fermées vivent dans ``services/workflow/conditions_de_porte.py``."""

    source: str
    champ: Optional[str] = Field(default=None, max_length=200)
    comparaison: str
    valeur: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _connue(self):
        from api.services.workflow.conditions_de_porte import COMPARAISONS_PAR_SOURCE, ETAPE

        if self.source not in COMPARAISONS_PAR_SOURCE:
            raise ValueError(f"source must be one of {tuple(COMPARAISONS_PAR_SOURCE)}")
        if self.comparaison not in COMPARAISONS_PAR_SOURCE[self.source]:
            raise ValueError(f"comparaison must be one of {COMPARAISONS_PAR_SOURCE[self.source]} for {self.source}")
        if self.source != ETAPE and not (self.champ or "").strip():
            raise ValueError("a rule needs a field (champ)")
        return self


class ConditionDePorteDTO(BaseModel):
    """[.mark] passages-fiables (lot A) : la condition d'une porte sur la fiche. Soit « étape complète » (tous les
    champs de l'étape obtenus, plus rien à confirmer), soit un champ de la fiche qui vaut une valeur (« refusé »
    compris). Vide = pas de condition."""

    etape_complete: bool = Field(default=False)
    champ: Optional[str] = Field(default=None, max_length=200)
    vaut: Optional[str] = Field(default=None, max_length=500)
    # [.mark] Partie 3, sous-lot 21 : la même condition, étendue (``services/workflow/conditions_de_porte.py``). Tout est
    # vide par défaut, donc absent du JSON d'un agent qui ne s'en sert pas : la lecture d'avant, au bit près.
    regles: Optional[List[RegleDePorteDTO]] = Field(default=None, max_length=20)
    combien: Optional[str] = Field(default=None)
    sinon: Optional[bool] = Field(default=None)
    toujours: Optional[bool] = Field(default=None)

    @field_validator("combien")
    @classmethod
    def _combien_connu(cls, valeur: Optional[str]) -> Optional[str]:
        from api.services.workflow.conditions_de_porte import COMBIEN

        if valeur in (None, "") or valeur in COMBIEN:
            return valeur or None
        raise ValueError(f"combien must be one of {COMBIEN}")

    @model_validator(mode="after")
    def _un_seul_genre(self):
        if self.sinon and self.toujours:
            raise ValueError("a gate condition is either « sinon » or « toujours », not both")
        return self


class _ConditionsDeChampsNodeDataMixin(BaseModel):
    # Les conditions des champs de l'étape (``champs_etape``). Un champ sans condition est toujours attendu.
    # Hors du formulaire généré : elles se posent dans la liste des champs de l'étape.
    conditions_de_champs: Optional[List[ConditionDeChampDTO]] = spec_field(
        default=None,
        spec_exclude=True,
        display_name="Step field conditions",
        description=(
            "Conditions on the call record under which a field of the step's list is expected. "
            "A field with no line here is always expected."
        ),
    )


class FinFigeeDTO(BaseModel):
    """[.mark] Une ligne des phrases de fin figées (A17) : si le champ de la fiche est
    rempli (ou vaut ``vaut``), cette phrase ; sans champ, la phrase par défaut."""

    champ: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Record field",
        description="Name of a field of the call record. Empty: the default sentence.",
    )
    vaut: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Equals",
        description="The value the field must hold. Empty: the field only has to be filled.",
    )
    phrase: str = spec_field(
        ...,
        min_length=1,
        max_length=1000,
        ui_type=PropertyType.string,
        display_name="Sentence",
        description="Spoken as is, then the call ends.",
        required=True,
    )


class _FinsFigeesNodeDataMixin(BaseModel):
    # [.mark] Chantier agents-specialises (lot 2, A17) : la liste ordonnée des phrases
    # de fin du nœud de fin. Le code dit la première dont la condition sur la fiche
    # est vraie, sans tour de modèle. Vide = comportement d'avant (la zone de texte).
    # Après le banc du 16/10 (C6, Evan) : réglable dans la fenêtre du nœud de fin, pour qu'un
    # spécialisé puisse porter la fin d'appel par la seule configuration à l'écran.
    # Lot 2 d'orchestrateur-trois-cerveaux (D5) : hors du formulaire généré. Le nœud de fin d'un
    # principal montrait la liste deux fois (le formulaire, et ``PhrasesDeFin``) ; désormais seul
    # ``PhrasesDeFin`` l'affiche, sur tout nœud de fin, et les données restent lues et écrites ici.
    fins: Optional[List[FinFigeeDTO]] = spec_field(
        default=None,
        spec_exclude=True,
        display_name="Fixed closing sentences",
        description=(
            "Ordered closing sentences: the first whose condition on the call record "
            "holds is spoken as is; a line without a field is the default."
        ),
    )


class _ChampsEtapeNodeDataMixin(BaseModel):
    # [.mark] Lot E d'agent-leger-greffier (P1) : les champs de la fiche que l'étape
    # recueille, dans l'ordre de priorité, séparés par des virgules. Une chaîne et non
    # une liste : le SDK et le validateur du MCP la lisent sans changement. Lue
    # seulement quand « Step field labels » est allumé. Vide = absent.
    champs_etape: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Step field labels",
        description=(
            "Record fields this step gathers, in order of priority, separated by "
            'commas. Used only when "Show the model what is known and what is expected" '
            "is on in the agent's settings: the code then names the missing ones "
            '("Still expected: …"), and the step\'s tools wait until they are known.'
        ),
        max_length=1000,
    )


class _ExtractionNodeDataMixin(BaseModel):
    extraction_enabled: bool = spec_field(
        default=False,
        ui_type=PropertyType.boolean,
        display_name="Enable Variable Extraction",
        description="When true, runs an LLM extraction pass for this node.",
    )
    extraction_prompt: Optional[str] = spec_field(
        default=None,
        ui_type=PropertyType.string,
        display_name="Extraction Prompt",
        description="Overall instructions guiding variable extraction.",
        display_options=DisplayOptions(show={"extraction_enabled": [True]}),
        editor="textarea",
    )
    extraction_variables: Optional[list[ExtractionVariableDTO]] = spec_field(
        default=None,
        display_name="Variables to Extract",
        description=(
            "Each entry declares one variable to capture, with its name, data "
            "type, and extraction hint. Call outcomes are configured separately "
            "in workflow settings."
        ),
        display_options=DisplayOptions(show={"extraction_enabled": [True]}),
    )


class _ToolDocumentRefsMixin(BaseModel):
    tool_uuids: Optional[List[str]] = spec_field(
        default=None,
        ui_type=PropertyType.tool_refs,
        display_name="Tools",
        description="Tools this node can invoke.",
        llm_hint="List of tool UUIDs from `list_tools`.",
    )
    document_uuids: Optional[List[str]] = spec_field(
        default=None,
        ui_type=PropertyType.document_refs,
        display_name="Knowledge Base Documents",
        description="Documents this node can reference.",
        llm_hint="List of document UUIDs from `list_documents`.",
    )
    mcp_tool_filters: Optional[Dict[str, List[str]]] = spec_field(
        default=None,
        spec_exclude=True,
    )


@node_spec(
    name="startCall",
    display_name="Start Call",
    description="Entry point of the workflow — plays a greeting and opens the conversation.",
    llm_hint=(
        "The entry point of every workflow (exactly one required). Plays an "
        "optional greeting, can fetch context from an external API before the "
        "call begins, and executes the first conversational turn."
    ),
    category=NodeCategory.call_node,
    icon="Play",
    examples=[
        NodeExample(
            name="warm_greeting",
            data={
                "name": "Greeting",
                "prompt": "Greet warmly and ask the caller's reason for calling.",
                "greeting_type": "text",
                "greeting": "Hi {{first_name}}, this is Sarah from Acme.",
                "allow_interrupt": True,
            },
        )
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0,
        max_incoming=0,
        min_instances=1,
        max_instances=1,
    ),
    property_order=(
        "name",
        "greeting_type",
        "greeting",
        "greeting_recording_id",
        "prompt",
        "champs_etape",
        "qui_decide_du_passage",
        "moment_du_passage",
        "delai_du_passage",
        "arbitre",
        "seuil_de_l_arbitre",
        "passation_par_le_code",
        "allow_interrupt",
        "add_global_prompt",
        "delayed_start",
        "delayed_start_duration",
        "extraction_enabled",
        "extraction_prompt",
        "extraction_variables",
        "tool_uuids",
        "document_uuids",
        "pre_call_fetch_mode",
        "pre_call_fetch_url",
        "pre_call_fetch_credential_uuid",
        "pre_call_fetch_remplace",
    ),
    field_overrides={
        "name": {
            "spec_default": "Start Call",
            "description": "Short identifier shown in the canvas and call logs.",
        },
        "prompt": {
            "description": (
                "Agent system prompt for the opening turn. Supports "
                "{{template_variables}} from pre-call fetch and the initial context."
            ),
            "placeholder": "Greet the caller warmly and ask how you can help today.",
        },
        "greeting_type": {
            "display_name": "Greeting Type",
            "description": (
                "Whether the optional greeting is spoken via TTS from text or "
                "played from a pre-recorded audio file."
            ),
            "options": [
                PropertyOption(value="text", label="Text (TTS)"),
                PropertyOption(value="audio", label="Pre-recorded Audio"),
            ],
            "spec_default": "text",
        },
        "greeting": {
            "display_name": "Greeting Text",
            "description": (
                "Text spoken via TTS at the start of the call. Supports "
                "{{template_variables}}. Leave empty to skip the greeting. "
            ),
            "display_options": DisplayOptions(show={"greeting_type": ["text"]}),
            "placeholder": "Hi {{first_name}}, this is Sarah from Acme.",
            "editor": "textarea",
        },
        "greeting_recording_id": {
            "display_name": "Greeting Recording",
            "description": "Pre-recorded audio file played at the start of the call.",
            "ui_type": PropertyType.recording_ref,
            "llm_hint": (
                "Value is the `recording_id` string. Use the `list_recordings` "
                "MCP tool to discover available recordings."
            ),
            "display_options": DisplayOptions(show={"greeting_type": ["audio"]}),
        },
        "allow_interrupt": {
            "description": "When true, the user can interrupt the agent mid-utterance.",
        },
        "tool_uuids": {
            "description": "Tools the agent can invoke during the opening turn.",
        },
        "document_uuids": {
            "description": "Documents the agent can reference.",
        },
        "delayed_start": {
            "display_name": "Delayed Start",
            "description": (
                "Set the initial listening window for outbound voicemail and screening "
                "handling. A brief human greeting can end the wait sooner."
            ),
        },
        "delayed_start_duration": {
            "display_name": "Delay Duration (seconds)",
            "description": (
                "Seconds to listen for a silent answer before opening. 0.1–10. "
                "Replaces the default 1.2-second listening window."
            ),
            "spec_default": DEFAULT_LISTENING_WINDOW_SECONDS,
            "min_value": 0.1,
            "max_value": 10.0,
            "display_options": DisplayOptions(show={"delayed_start": [True]}),
        },
        "pre_call_fetch_mode": {
            "display_name": "Pre-Call Data Fetch",
            "description": (
                "Controls when a POST request is made to enrich the call context "
                "before the Start node opens."
            ),
            "options": [
                PropertyOption(value="disabled", label="Disabled"),
                PropertyOption(value="always", label="Always"),
                PropertyOption(value="inbound", label="Inbound calls only"),
                PropertyOption(value="outbound", label="Outbound calls only"),
            ],
            "spec_default": "disabled",
        },
        "pre_call_fetch_url": {
            "display_name": "Endpoint URL",
            "description": (
                "URL the pre-call POST request is sent to. The request body "
                "includes caller and called numbers."
            ),
            "ui_type": PropertyType.url,
            "display_options": DisplayOptions(
                show={"pre_call_fetch_mode": ["always", "inbound", "outbound"]}
            ),
            "placeholder": "https://api.example.com/customer-lookup",
        },
        "pre_call_fetch_credential_uuid": {
            "display_name": "Authentication",
            "description": "Optional credential attached to the pre-call request.",
            "ui_type": PropertyType.credential_ref,
            "llm_hint": "Credential UUID from `list_credentials`.",
            "display_options": DisplayOptions(
                show={"pre_call_fetch_mode": ["always", "inbound", "outbound"]}
            ),
        },
        # [.mark] RA-C : la saisie de l'ordre d'injection (audit 02 B2), dans la section « avant ».
        "pre_call_fetch_remplace": {
            "display_name": "Objects the lookup may replace",
            "description": (
                "Names of agent objects (comma-separated) that the pre-call lookup is "
                "allowed to replace. Empty = the lookup never replaces an agent object; "
                "each replacement is traced in the run."
            ),
            "llm_hint": "Object names, comma-separated. Leave empty unless the lookup must override an object.",
            "display_options": DisplayOptions(
                show={"pre_call_fetch_mode": ["always", "inbound", "outbound"]}
            ),
            "placeholder": "brands, opening_hours",
        },
    },
)
class StartCallNodeData(
    BaseNodeData,
    _PromptedNodeDataMixin,
    # fiabilite-de-la-conversation, lot C (C1) : la liste des champs de l'étape (et leurs conditions) vaut aussi
    # sur l'étape de départ, comme sur une étape d'agent (même mixins). Vide = comportement d'avant.
    _ChampsEtapeNodeDataMixin,
    _ExtractionNodeDataMixin,
    _ToolDocumentRefsMixin,
    _TravailDeFondNodeDataMixin,
    _VeriteDesActionsNodeDataMixin,
    _DeclenchementNodeDataMixin,
    _ConditionsDeChampsNodeDataMixin,
    _PassageNodeDataMixin,
    _VersionDuGabaritNodeDataMixin,
):
    is_start: bool = spec_field(default=True, spec_exclude=True)
    greeting: Optional[str] = spec_field(default=None, ui_type=PropertyType.string)
    greeting_type: Optional[str] = spec_field(
        default=None, ui_type=PropertyType.options
    )
    greeting_recording_id: Optional[str] = spec_field(
        default=None, ui_type=PropertyType.recording_ref
    )
    delayed_start: bool = spec_field(default=False, ui_type=PropertyType.boolean)
    delayed_start_duration: Optional[float] = spec_field(
        default=None, ui_type=PropertyType.number
    )
    pre_call_fetch_mode: PreCallFetchMode = spec_field(
        default=PreCallFetchMode.disabled, ui_type=PropertyType.options
    )
    pre_call_fetch_url: Optional[str] = spec_field(
        default=None, ui_type=PropertyType.url
    )
    pre_call_fetch_credential_uuid: Optional[str] = spec_field(
        default=None, ui_type=PropertyType.credential_ref
    )
    # [.mark] RA-B R4d / RA-C : les objets que la lecture avant l'appel peut remplacer (noms séparés par des virgules),
    # saisis dans la section « avant » de l'étape de départ.
    pre_call_fetch_remplace: Optional[str] = spec_field(
        default=None, ui_type=PropertyType.string
    )

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_pre_call_fetch_toggle(cls, data):
        """Deprecated input shim for the pre-#638 ``pre_call_fetch_enabled``.

        Stored definitions were migrated by alembic ``f3a1c47b9e02``, so this
        only catches writes from clients still on the old field — old SDK pins
        and hand-rolled API callers. Without it the key would be dropped
        silently (node data models ignore extras) and the node would fall back
        to ``disabled``, turning off a fetch the caller asked for.

        Remove once those clients are gone; the field is no longer emitted by
        the UI, the SDKs, or the node spec.
        """
        if not isinstance(data, dict) or "pre_call_fetch_enabled" not in data:
            return data

        data = dict(data)
        legacy_enabled = data.pop("pre_call_fetch_enabled")
        # An explicit mode always wins — a caller sending both means the new
        # field, with the legacy key left over from whatever it round-tripped.
        if data.get("pre_call_fetch_mode") is None:
            data["pre_call_fetch_mode"] = (
                PreCallFetchMode.always if legacy_enabled else PreCallFetchMode.disabled
            )
        return data


@node_spec(
    name="agentNode",
    display_name="Agent Node",
    description="Conversational step — the LLM runs one focused exchange.",
    llm_hint=(
        "Mid-call step executed by the LLM. Most workflows are a chain of agent "
        "nodes connected by edges that describe transition conditions. Each agent "
        "node can invoke tools and reference documents."
    ),
    category=NodeCategory.call_node,
    icon="Headset",
    examples=[
        NodeExample(
            name="qualify_lead",
            data={
                "name": "Qualify Budget",
                "prompt": "Ask about budget and timeline. Capture both before transitioning.",
                "allow_interrupt": True,
                "extraction_enabled": True,
                "extraction_prompt": "Extract budget amount and rough timeline.",
                "extraction_variables": [
                    {
                        "name": "budget_usd",
                        "type": "number",
                        "prompt": "Stated budget in USD",
                    },
                    {
                        "name": "timeline",
                        "type": "string",
                        "prompt": "When they want to start",
                    },
                ],
            },
        )
    ],
    graph_constraints=GraphConstraints(min_incoming=1),
    property_order=(
        "name",
        "prompt",
        "premiere_replique",
        "champs_etape",
        "qui_decide_du_passage",
        "moment_du_passage",
        "delai_du_passage",
        "arbitre",
        "seuil_de_l_arbitre",
        "passation_par_le_code",
        "allow_interrupt",
        "add_global_prompt",
        "extraction_enabled",
        "extraction_prompt",
        "extraction_variables",
        "tool_uuids",
        "document_uuids",
    ),
    field_overrides={
        "name": {
            "spec_default": "Agent",
            "description": (
                "Short identifier for this step (e.g., 'Qualify Budget'). Appears "
                "in call logs and edge transition tools."
            ),
        },
        "prompt": {
            "description": (
                "Agent system prompt for this step. Supports {{template_variables}} "
                "from extraction or pre-call fetch."
            ),
            "placeholder": "Ask the caller about their budget and timeline.",
        },
        "allow_interrupt": {
            "description": (
                "When true, the user can interrupt the agent mid-utterance. Set "
                "false for non-interruptible disclosures."
            ),
            "spec_default": True,
        },
        "tool_uuids": {
            "description": "Tools the agent can invoke during this step.",
        },
        "document_uuids": {
            "description": "Documents the agent can reference during this step.",
        },
    },
)
class AgentNodeData(
    BaseNodeData,
    _PromptedNodeDataMixin,
    _PremiereRepliqueNodeDataMixin,
    _ChampsEtapeNodeDataMixin,
    _ExtractionNodeDataMixin,
    _ToolDocumentRefsMixin,
    _RetourAuPrincipalNodeDataMixin,
    _EtapeDeRetourNodeDataMixin,
    _TravailDeFondNodeDataMixin,
    _VeriteDesActionsNodeDataMixin,
    _DeclenchementNodeDataMixin,
    _ConditionsDeChampsNodeDataMixin,
    _PassageNodeDataMixin,
    _VersionDuGabaritNodeDataMixin,
):
    pass


@node_spec(
    name="endCall",
    display_name="End Call",
    description="Closes the conversation and hangs up.",
    llm_hint=(
        "Terminal node that politely closes the conversation. Variable extraction "
        "can run before hangup. A workflow can have multiple endCall nodes reached "
        "via different edge conditions."
    ),
    category=NodeCategory.call_node,
    icon="OctagonX",
    examples=[
        NodeExample(
            name="successful_close",
            data={
                "name": "Successful Close",
                "prompt": "Confirm the appointment time, thank the caller, and end the call.",
                "add_global_prompt": False,
            },
        )
    ],
    graph_constraints=GraphConstraints(min_incoming=1, min_outgoing=0, max_outgoing=0),
    property_order=(
        "name",
        "prompt",
        "premiere_replique",
        "add_global_prompt",
        "extraction_enabled",
        "extraction_prompt",
        "extraction_variables",
    ),
    field_overrides={
        "name": {
            "spec_default": "End Call",
            "description": (
                "Short identifier shown in call logs. Should describe the ending "
                "context (e.g., 'Successful close', 'Polite decline')."
            ),
        },
        "prompt": {
            "description": (
                "Agent system prompt for the closing exchange. Supports "
                "{{template_variables}} from extraction or pre-call fetch."
            ),
            "placeholder": "Thank the caller and confirm next steps before ending the call.",
        },
        "allow_interrupt": {"spec_exclude": True},
        "add_global_prompt": {
            "description": (
                "When true and a Global node exists, prepends the global prompt "
                "to this node's prompt at runtime."
            ),
            "spec_default": False,
        },
        "extraction_enabled": {
            "description": (
                "When true, runs an LLM extraction pass before hangup to capture "
                "variables from the conversation."
            )
        },
        "extraction_prompt": {
            "description": (
                "Overall instructions guiding how variables should be extracted "
                "from the conversation."
            )
        },
        "extraction_variables": {
            "description": (
                "Each entry declares one variable to capture from the conversation, "
                "with its name, data type, and a per-variable extraction hint."
            )
        },
    },
)
class EndCallNodeData(
    BaseNodeData,
    _PromptedNodeDataMixin,
    _PremiereRepliqueNodeDataMixin,
    _ExtractionNodeDataMixin,
    _FinsFigeesNodeDataMixin,
    _VersionDuGabaritNodeDataMixin,
):
    is_end: bool = spec_field(default=True, spec_exclude=True)


@node_spec(
    name="globalNode",
    display_name="Global Node",
    description="Persona/tone appended to every agent node's prompt.",
    llm_hint=(
        "System-level prompt appended to every prompted node whose "
        "`add_global_prompt` is true. Use it for persona, tone, and shared "
        "rules that apply across the entire conversation. At most one global "
        "node per workflow."
    ),
    category=NodeCategory.global_node,
    icon="Globe",
    examples=[
        NodeExample(
            name="basic_persona",
            description="Establishes a consistent persona across the call.",
            data={
                "name": "Persona",
                "prompt": (
                    "You are Sarah, a polite and warm representative from Acme Corp. "
                    "Always thank the caller for their time and speak in short "
                    "conversational sentences."
                ),
            },
        )
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0,
        max_incoming=0,
        min_outgoing=0,
        max_outgoing=0,
        max_instances=1,
    ),
    property_order=("name", "prompt"),
    field_overrides={
        "name": {
            "spec_default": "Global Node",
            "description": (
                "Short identifier shown in the canvas and call logs. Has no "
                "runtime effect."
            ),
        },
        "prompt": {
            "display_name": "Global Prompt",
            "description": (
                "Text appended to every prompted node's system prompt when that "
                "node has `add_global_prompt=true`. Supports {{template_variables}}."
            ),
            "placeholder": (
                "You are a friendly assistant calling on behalf of {{company_name}}."
            ),
            "spec_default": (
                "You are a helpful assistant whose mode of interaction with the "
                "user is voice. So don't use any special characters which can not "
                "be pronounced. Use short sentences and simple language."
            ),
        },
        "allow_interrupt": {"spec_exclude": True},
        "add_global_prompt": {"spec_exclude": True},
    },
)
class GlobalNodeData(BaseNodeData, _PromptedNodeDataMixin, _VersionDuGabaritNodeDataMixin):
    pass


@node_spec(
    name="trigger",
    display_name="API Trigger",
    description="Public HTTP endpoints that triggers the agent and make a call over telephone.",
    llm_hint=(
        "Exposes two public HTTP POST endpoints derived from the auto-generated "
        "`trigger_path`:\n"
        "  • Production: `<backend>/api/v1/public/agent/<trigger_path>` — runs "
        "the published agent. Use this from production systems.\n"
        "  • Test: `<backend>/api/v1/public/agent/test/<trigger_path>` — runs "
        "the latest draft, useful for verifying changes before publishing. Falls "
        "back to the published agent when no draft exists.\n"
        "Both require an API key in the `X-API-Key` header.\n"
        "Request body fields:\n"
        "  • `phone_number` (string, required) — destination to dial.\n"
        "  • `initial_context` (object, optional) — merged into the run's initial context.\n"
        "    To override the Start-node greeting for one call, provide "
        "`greeting_override`: either "
        '`{"type": "text", "text": "Hi {{name}}"}` or '
        '`{"type": "audio", "recording_id": "welcome-message"}`. '
        "A valid override takes precedence over the saved Start-node greeting.\n"
        "  • `telephony_configuration_id` (int, optional) — pick a specific telephony "
        "configuration for the call. Must belong to the same organization as the "
        "trigger. When omitted, the org's default outbound configuration is used.\n"
        "  • `from_phone_number_id` (int, optional) — pick the caller-ID number to "
        "use. It must be active and registered to the resolved telephony configuration."
    ),
    category=NodeCategory.trigger,
    icon="Webhook",
    examples=[
        NodeExample(name="default", data={"name": "Inbound Trigger", "enabled": True})
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0,
        max_incoming=0,
        max_instances=1,
    ),
    property_order=("name", "enabled", "trigger_path"),
    field_overrides={
        "name": {
            "spec_default": "API Trigger",
            "description": "Short identifier shown in the canvas. No runtime effect.",
        },
        "enabled": {
            "display_name": "Enabled",
            "description": "When false, the trigger URL returns 404.",
        },
        "trigger_path": {
            "display_name": "Trigger Path",
            "description": (
                "Path segment that uniquely identifies "
                "this trigger. Used in both URLs:\n"
                "  • Production: `/api/v1/public/agent/<trigger_path>` — executes "
                "the published agent.\n"
                "  • Test: `/api/v1/public/agent/test/<trigger_path>` — executes "
                "the latest draft.\n"
                "Can be customized to a descriptive value up to 36 characters "
                "using letters, numbers, hyphens, or underscores."
            ),
        },
    },
)
class TriggerNodeData(BaseNodeData):
    trigger_path: Optional[str] = spec_field(default=None, ui_type=PropertyType.string)
    enabled: bool = spec_field(default=True, ui_type=PropertyType.boolean)


@node_spec(
    name="webhook",
    display_name="Webhook",
    description=(
        "Sync data extracted during the conversation back to your systems after the call."
    ),
    llm_hint=(
        "Sends an HTTP request to an external system after the workflow completes. "
        "The payload is a Jinja-templated JSON body with access to "
        "`workflow_run_id`, `initial_context`, `gathered_context`, `annotations`, "
        "and call metadata."
    ),
    category=NodeCategory.integration,
    icon="Link2",
    examples=[
        NodeExample(
            name="post_to_crm",
            data={
                "name": "Notify CRM",
                "enabled": True,
                "http_method": "POST",
                "endpoint_url": "https://crm.example.com/calls",
                "payload_template": {
                    "run_id": "{{workflow_run_id}}",
                    "outcome": "{{gathered_context.call_disposition}}",
                },
            },
        )
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0, max_incoming=0, min_outgoing=0, max_outgoing=0
    ),
    property_order=(
        "name",
        "enabled",
        "http_method",
        "endpoint_url",
        "credential_uuid",
        "custom_headers",
        "payload_template",
    ),
    field_overrides={
        "name": {
            "spec_default": "Webhook",
            "description": "Short identifier shown in the canvas and run logs.",
        },
        "enabled": {
            "display_name": "Enabled",
            "description": "When false, the webhook is skipped at run time.",
        },
        "http_method": {
            "display_name": "HTTP Method",
            "description": "HTTP verb used for the outbound request.",
            "options": [
                PropertyOption(value="GET", label="GET"),
                PropertyOption(value="POST", label="POST"),
                PropertyOption(value="PUT", label="PUT"),
                PropertyOption(value="PATCH", label="PATCH"),
                PropertyOption(value="DELETE", label="DELETE"),
            ],
            "spec_default": "POST",
        },
        "endpoint_url": {
            "display_name": "Endpoint URL",
            "description": "URL the request is sent to.",
            "ui_type": PropertyType.url,
            "placeholder": "https://api.example.com/webhook",
        },
        "credential_uuid": {
            "display_name": "Authentication",
            "description": "Optional credential applied as the Authorization header.",
            "ui_type": PropertyType.credential_ref,
            "llm_hint": "Credential UUID from `list_credentials`.",
        },
        "custom_headers": {
            "display_name": "Custom Headers",
            "description": "Additional HTTP headers to include with the request.",
        },
        "payload_template": {
            "display_name": "Payload Template",
            "description": (
                "JSON body of the request. Values are Jinja-rendered against the "
                "run context — `{{workflow_run_id}}`, `{{gathered_context.foo}}`, "
                "`{{annotations.qa_xxx}}`, etc."
            ),
            "ui_type": PropertyType.json,
            "spec_default": {
                "call_id": "{{workflow_run_id}}",
                "first_name": "{{initial_context.first_name}}",
                "rsvp": "{{gathered_context.rsvp}}",
                "duration": "{{cost_info.call_duration_seconds}}",
                "recording_url": "{{recording_url}}",
                "user_recording_url": "{{user_recording_url}}",
                "bot_recording_url": "{{bot_recording_url}}",
                "transcript_url": "{{transcript_url}}",
            },
        },
    },
)
class WebhookNodeData(BaseNodeData):
    enabled: bool = spec_field(default=True, ui_type=PropertyType.boolean)
    http_method: Optional[str] = spec_field(default=None, ui_type=PropertyType.options)
    endpoint_url: Optional[str] = spec_field(default=None, ui_type=PropertyType.url)
    credential_uuid: Optional[str] = spec_field(
        default=None, ui_type=PropertyType.credential_ref
    )
    custom_headers: Optional[list[CustomHeaderDTO]] = spec_field(default=None)
    payload_template: Optional[dict] = spec_field(
        default=None, ui_type=PropertyType.json
    )


@node_spec(
    name="qa",
    display_name="QA Analysis",
    description="Run LLM quality analysis on the call transcript.",
    llm_hint=(
        "Runs an LLM quality review on the call transcript after completion. "
        "Per-node analysis splits the conversation by node and evaluates each "
        "segment against the configured system prompt. Sampling, minimum "
        "duration, and voicemail filters are supported."
    ),
    category=NodeCategory.integration,
    icon="ClipboardCheck",
    examples=[
        NodeExample(
            name="basic_qa",
            data={
                "name": "Compliance Check",
                "qa_enabled": True,
                "qa_system_prompt": (
                    "You are a compliance reviewer. Review the transcript and "
                    "produce a JSON object with `tags`, `summary`, "
                    "`call_quality_score`, and `overall_sentiment`."
                ),
                "qa_min_call_duration": 30,
                "qa_sample_rate": 100,
            },
        )
    ],
    graph_constraints=GraphConstraints(
        min_incoming=0, max_incoming=0, min_outgoing=0, max_outgoing=0
    ),
    property_order=(
        "name",
        "qa_enabled",
        "qa_system_prompt",
        "qa_min_call_duration",
        "qa_voicemail_calls",
        "qa_sample_rate",
        "qa_use_workflow_llm",
        "qa_provider",
        "qa_model",
        "qa_api_key",
        "qa_endpoint",
    ),
    field_overrides={
        "name": {
            "spec_default": "QA Analysis",
            "description": "Short identifier for this QA configuration.",
        },
        "qa_enabled": {
            "display_name": "Enabled",
            "description": "When false, the QA run is skipped.",
        },
        "qa_system_prompt": {
            "display_name": "System Prompt",
            "description": (
                "Instructions to the QA reviewer LLM. Supports placeholders: "
                "`{node_summary}`, `{previous_conversation_summary}`, "
                "`{transcript}`, `{metrics}`."
            ),
            "spec_default": DEFAULT_QA_SYSTEM_PROMPT,
            "editor": "textarea",
        },
        "qa_min_call_duration": {
            "display_name": "Minimum Call Duration (seconds)",
            "description": "Calls shorter than this are skipped.",
            "min_value": 0,
        },
        "qa_voicemail_calls": {
            "display_name": "Include Voicemail Calls",
            "description": "When false, calls flagged as voicemail are skipped.",
        },
        "qa_sample_rate": {
            "display_name": "Sample Rate (%)",
            "description": (
                "Percent of eligible calls QA'd. 100 means every call; lower "
                "values use random sampling."
            ),
            "min_value": 1,
            "max_value": 100,
        },
        "qa_use_workflow_llm": {
            "display_name": "Use Workflow's LLM",
            "description": (
                "When true, the QA pass uses the same LLM the workflow runs with. "
                "Set false to specify a separate provider/model."
            ),
        },
        "qa_provider": {
            "display_name": "QA LLM Provider",
            "description": "LLM provider used for the QA pass.",
            "options": [
                PropertyOption(value="openai", label="OpenAI"),
                PropertyOption(value="azure", label="Azure OpenAI"),
                PropertyOption(value="openrouter", label="OpenRouter"),
                PropertyOption(value="anthropic", label="Anthropic"),
            ],
            "display_options": DisplayOptions(show={"qa_use_workflow_llm": [False]}),
        },
        "qa_model": {
            "display_name": "QA Model",
            "description": (
                "Model identifier (e.g., 'gpt-4o', 'claude-sonnet-4-6'). "
                "Provider-specific."
            ),
            "spec_default": "default",
            "display_options": DisplayOptions(show={"qa_use_workflow_llm": [False]}),
        },
        "qa_api_key": {
            "display_name": "API Key",
            "description": "API key for the chosen provider.",
            "display_options": DisplayOptions(show={"qa_use_workflow_llm": [False]}),
        },
        "qa_endpoint": {
            "display_name": "Azure Endpoint",
            "description": "Required for the Azure provider.",
            "ui_type": PropertyType.url,
            "display_options": DisplayOptions(
                show={"qa_use_workflow_llm": [False], "qa_provider": ["azure"]}
            ),
        },
    },
)
class QANodeData(BaseNodeData):
    qa_enabled: bool = spec_field(default=True, ui_type=PropertyType.boolean)
    qa_use_workflow_llm: bool = spec_field(default=True, ui_type=PropertyType.boolean)
    qa_provider: Optional[str] = spec_field(default=None, ui_type=PropertyType.options)
    qa_model: Optional[str] = spec_field(default=None, ui_type=PropertyType.string)
    qa_api_key: Optional[str] = spec_field(default=None, ui_type=PropertyType.string)
    qa_endpoint: Optional[str] = spec_field(default=None, ui_type=PropertyType.url)
    qa_system_prompt: Optional[str] = spec_field(
        default=None, ui_type=PropertyType.string
    )
    qa_min_call_duration: int = spec_field(default=15, ui_type=PropertyType.number)
    qa_voicemail_calls: bool = spec_field(default=False, ui_type=PropertyType.boolean)
    qa_sample_rate: int = spec_field(default=100, ui_type=PropertyType.number)


# Union of every per-type data class — useful as a type annotation on
# consumers that handle any node data without dispatching on type. Cannot
# be called as a constructor; use the per-type class directly.
NodeDataDTO = Union[
    StartCallNodeData,
    AgentNodeData,
    EndCallNodeData,
    GlobalNodeData,
    TriggerNodeData,
    WebhookNodeData,
    QANodeData,
]


# ─────────────────────────────────────────────────────────────────────────
# Per-type RF nodes.
#
# Core node variants keep concrete helper classes for tests and type-aware
# consumers. The persisted workflow DTO itself validates `type` dynamically
# against the core registry plus any integration packages.
# ─────────────────────────────────────────────────────────────────────────


class _RFNodeBase(BaseModel):
    id: str
    position: Position


def _require_prompt(data, type_label: str) -> None:
    prompt = getattr(data, "prompt", None)
    if not prompt or len(prompt.strip()) == 0:
        raise ValueError(f"Prompt is required for {type_label} nodes")


class StartCallRFNode(_RFNodeBase):
    type: Literal["startCall"] = "startCall"
    data: StartCallNodeData

    @model_validator(mode="after")
    def _validate(self):
        _require_prompt(self.data, "start")
        return self


class AgentRFNode(_RFNodeBase):
    type: Literal["agentNode"] = "agentNode"
    data: AgentNodeData

    @model_validator(mode="after")
    def _validate(self):
        _require_prompt(self.data, "agent")
        return self


class EndCallRFNode(_RFNodeBase):
    type: Literal["endCall"] = "endCall"
    data: EndCallNodeData

    @model_validator(mode="after")
    def _validate(self):
        _require_prompt(self.data, "end")
        return self


class GlobalRFNode(_RFNodeBase):
    type: Literal["globalNode"] = "globalNode"
    data: GlobalNodeData

    @model_validator(mode="after")
    def _validate(self):
        _require_prompt(self.data, "global")
        return self


class TriggerRFNode(_RFNodeBase):
    type: Literal["trigger"] = "trigger"
    data: TriggerNodeData


class WebhookRFNode(_RFNodeBase):
    type: Literal["webhook"] = "webhook"
    data: WebhookNodeData


class QARFNode(_RFNodeBase):
    type: Literal["qa"] = "qa"
    data: QANodeData


_PROMPT_REQUIRED_NODE_TYPES: dict[str, str] = {
    NodeType.startNode.value: "start",
    NodeType.agentNode.value: "agent",
    NodeType.endNode.value: "end",
    NodeType.globalNode.value: "global",
}


class RFNodeDTO(_RFNodeBase):
    type: str = Field(..., min_length=1)
    data: Any

    @field_validator("type")
    @classmethod
    def _validate_type(cls, value: str) -> str:
        if get_node_data_model(value) is None:
            raise ValueError(f"Unknown node type: {value!r}")
        return value

    @model_validator(mode="after")
    def _validate(self):
        data_model = get_node_data_model(self.type)
        if data_model is None:
            raise ValueError(f"Unknown node type: {self.type!r}")

        self.data = data_model.model_validate(self.data)

        prompt_label = _PROMPT_REQUIRED_NODE_TYPES.get(self.type)
        if prompt_label:
            _require_prompt(self.data, prompt_label)

        return self


# ─────────────────────────────────────────────────────────────────────────
# Edges
# ─────────────────────────────────────────────────────────────────────────


class EdgeDataDTO(BaseModel):
    label: str = Field(..., min_length=1)
    condition: str = Field(..., min_length=1)
    transition_speech: Optional[str] = None
    transition_speech_type: Optional[str] = None  # 'text' or 'audio'
    transition_speech_recording_id: Optional[str] = None
    # [.mark] passages-fiables (lot A) : la condition de la porte sur la fiche (étape complète, ou champ = valeur).
    condition_sur_la_fiche: Optional[ConditionDePorteDTO] = None
    # [.mark] L6+ (audit 01 A8) : l'identifiant STABLE de la porte, le nom de la fonction que le modèle appelle. Posé une fois
    # (``services/workflow/portes.py``), gardé quand on renomme le libellé. Absent : le nom vient du libellé, comme avant.
    identifiant: Optional[str] = Field(default=None, pattern=r"^[a-z0-9_]{1,200}$")
    # [.mark] Agent fiable (17/11, appel 2624) : la porte est FERMÉE au modèle tant qu'un connecteur déclare une action ouverte (une
    # commande pas encore enregistrée) : le modèle ne la voit pas, il n'a rien à rattraper. Absent : la porte est toujours offerte.
    fermee_si_action_ouverte: Optional[bool] = None
    # [.mark] Clôture, lot B4 (M8) : la porte est un DÉTOUR : offerte même quand une action est ouverte, l'action reste gardée et, quand le détour est
    # fini, le code ramène l'appel à l'agent qui la tient (``groupe.passations.porteur_de_l_action_ouverte``). Absent : retour au principal, comme avant.
    garde_l_action_ouverte: Optional[bool] = None


class RFEdgeDTO(BaseModel):
    id: str
    source: str
    target: str
    data: EdgeDataDTO


class ReactFlowDTO(BaseModel):
    nodes: List[RFNodeDTO]
    edges: List[RFEdgeDTO]

    @model_validator(mode="after")
    def _referential_integrity(self):
        node_ids = {n.id for n in self.nodes}
        line_errors: list[dict[str, str]] = []

        for idx, edge in enumerate(self.edges):
            for endpoint in (edge.source, edge.target):
                if endpoint not in node_ids:
                    line_errors.append(
                        dict(
                            loc=("edges", idx),
                            type="missing_node",
                            msg="Edge references missing node",
                            input=edge.model_dump(mode="python"),
                            ctx={"edge_id": edge.id, "endpoint": endpoint},
                        )
                    )

        if line_errors:
            raise ValidationError.from_exception_data(
                title="ReactFlowDTO validation failed",
                line_errors=line_errors,
            )

        return self


_CORE_NODE_DATA_CLASSES: dict[str, type[BaseNodeData]] = {
    NodeType.startNode.value: StartCallNodeData,
    NodeType.agentNode.value: AgentNodeData,
    NodeType.endNode.value: EndCallNodeData,
    NodeType.globalNode.value: GlobalNodeData,
    NodeType.trigger.value: TriggerNodeData,
    NodeType.webhook.value: WebhookNodeData,
    NodeType.qa.value: QANodeData,
}


def get_node_data_model(type_name: str) -> type[BaseNodeData] | None:
    return _CORE_NODE_DATA_CLASSES.get(type_name) or get_integration_node_data_model(
        type_name
    )


def all_node_type_names() -> set[str]:
    return set(_CORE_NODE_DATA_CLASSES) | {
        node.type_name for package in all_packages() for node in package.nodes
    }


def sanitize_workflow_definition(definition: dict | None) -> dict | None:
    """Strip unknown fields from each node.data and edge.data so UI-only
    runtime state (`invalid`, `validationMessage`, etc.) doesn't leak into
    persisted workflow JSON.

    Only `.data` is filtered — top-level keys on nodes/edges/definition
    (viewport, ReactFlow-computed width/height, etc.) are preserved as-is.
    This is a stripper, not a validator: it doesn't enforce required fields
    or run model_validators, so partial drafts save cleanly.
    """
    if not definition:
        return definition

    out = dict(definition)
    raw_nodes = out.get("nodes")
    if isinstance(raw_nodes, list):
        out["nodes"] = [_sanitize_node(n) for n in raw_nodes]
    raw_edges = out.get("edges")
    if isinstance(raw_edges, list):
        out["edges"] = [_sanitize_edge(e) for e in raw_edges]
    return out


def _sanitize_node(node):
    if not isinstance(node, dict):
        return node
    data_cls = get_node_data_model(node.get("type"))
    raw_data = node.get("data")
    if not data_cls or not isinstance(raw_data, dict):
        return node
    allowed = data_cls.model_fields.keys()
    data = {k: v for k, v in raw_data.items() if k in allowed}
    # [.mark] Plan porte-parlee (D18) : le formulaire du nœud envoie le champ vide
    # dans chaque étape ; vide = absent, et le JSON d'un agent qui ne s'en sert
    # pas reste identique à ce qu'il était avant le champ.
    if not str(data.get("premiere_replique") or "").strip():
        data.pop("premiere_replique", None)
    # [.mark] Lot E d'agent-leger-greffier : même règle pour les étiquettes de l'étape.
    if not str(data.get("champs_etape") or "").strip():
        data.pop("champs_etape", None)
    # [.mark] Lot 5 de correctifs-apres-banc-commun : vide = le défaut (lot 11 : allumée sur une étape qui écrit), le
    # JSON d'un agent qui n'y touche pas ne change pas.
    if data.get("verite_des_actions") is None:
        data.pop("verite_des_actions", None)
    # [.mark] Lots 6 et 7 : vide ou « libre » = comportement d'avant, rien n'est écrit dans le JSON de l'agent.
    if data.get("declenchement_de_l_action") in (None, "", "libre"):
        data.pop("declenchement_de_l_action", None)
    if not str(data.get("demande_type") or "").strip():
        data.pop("demande_type", None)
    if not data.get("conditions_de_champs"):
        data.pop("conditions_de_champs", None)
    # [.mark] passages-fiables : vide = le défaut (« agent » : comportement d'avant), rien n'est écrit dans le JSON.
    for cle in ("qui_decide_du_passage", "moment_du_passage"):
        if not str(data.get(cle) or "").strip():
            data.pop(cle, None)
    for cle in ("delai_du_passage", "arbitre", "seuil_de_l_arbitre"):
        if data.get(cle) is None or data.get(cle) == "":
            data.pop(cle, None)
    # [.mark] Lot P (P3) : éteint = rien n'est écrit dans le JSON de l'agent.
    if data.get("passation_par_le_code") is not True:
        data.pop("passation_par_le_code", None)
    return {**node, "data": data}


def _sanitize_edge(edge):
    if not isinstance(edge, dict):
        return edge
    raw_data = edge.get("data")
    if not isinstance(raw_data, dict):
        return edge
    allowed = EdgeDataDTO.model_fields.keys()
    data = {k: v for k, v in raw_data.items() if k in allowed}
    # [.mark] passages-fiables : une condition vide (ni étape complète, ni champ) n'est pas écrite. Sous-lot 21 : ni
    # règles, ni « sinon », ni « toujours » non plus ; les clés nouvelles vides ne sont pas écrites.
    condition = data.get("condition_sur_la_fiche")
    if not isinstance(condition, dict) or not (
        condition.get("etape_complete")
        or str(condition.get("champ") or "").strip()
        or condition.get("regles")
        or condition.get("sinon") is True
        or condition.get("toujours") is True
    ):
        data.pop("condition_sur_la_fiche", None)
    else:
        propre = dict(condition)
        for cle in ("regles", "combien", "sinon", "toujours"):
            if propre.get(cle) in (None, "", [], False):
                propre.pop(cle, None)
        data["condition_sur_la_fiche"] = propre
    return {**edge, "data": data}
