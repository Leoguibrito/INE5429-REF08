EQUIPE ?= a
PORTA ?= 8001
PYTHON ?= python3
INSTANCIA ?= local
TAMANHO ?=
PERFIL ?=
SEMENTE ?=
REFERENCIA ?=
REGRAS ?=
LIMIAR ?= 0.30
EVIDENCIAS ?= runtime/verificacoes
RUN_ARGS ?=
POPULATION_ARGS = $(if $(TAMANHO),--size $(TAMANHO)) $(if $(PERFIL),--profile $(PERFIL)) $(if $(SEMENTE),--seed $(SEMENTE)) $(if $(REFERENCIA),--reference-date $(REFERENCIA)) $(if $(REGRAS),--rules $(REGRAS))
LOCAL_ARGS = --instance $(INSTANCIA) --port $(PORTA) --threshold $(LIMIAR) $(POPULATION_ARGS)

.PHONY: up down demo test unit data report local-up local-down local-test local-demo local-reset partial3 partial4 family family-docker reset extensions charts
up:
	$(PYTHON) scripts/manage.py up --equipe $(EQUIPE) --port $(PORTA) $(POPULATION_ARGS)
down:
	$(PYTHON) scripts/manage.py down --equipe $(EQUIPE)
demo:
	$(PYTHON) scripts/demo.py --base-url http://127.0.0.1:$(PORTA) --credentials .secrets/$(EQUIPE)/credentials.json
test:
	$(PYTHON) -m pytest -q
unit:
	$(PYTHON) -m pytest -q -m "not integration"
data:
	$(PYTHON) -m minicic.data generate --output runtime/dataset.json $(POPULATION_ARGS)
reset:
	$(PYTHON) scripts/manage.py reset --equipe $(EQUIPE) --confirm $(CONFIRMAR) $(POPULATION_ARGS)
report:
	cd Relatorio && latexmk -pdf -interaction=nonstopmode -halt-on-error -file-line-error main.tex
local-up:
	$(PYTHON) scripts/local_runtime.py up $(LOCAL_ARGS)
local-down:
	$(PYTHON) scripts/local_runtime.py down $(LOCAL_ARGS)
local-test:
	$(PYTHON) scripts/local_runtime.py test $(LOCAL_ARGS) --output $(EVIDENCIAS)
local-demo:
	$(PYTHON) scripts/demo.py --credentials .secrets/$(INSTANCIA)/credentials.json --base-url http://127.0.0.1:$(PORTA) --output $(EVIDENCIAS)/demo.json

local-reset:
	$(PYTHON) scripts/local_runtime.py reset $(LOCAL_ARGS) --confirm $(CONFIRMAR)
partial3:
	$(PYTHON) scripts/experiments.py

partial4:
	$(PYTHON) scripts/partial4.py $(RUN_ARGS)
family:
	$(PYTHON) scripts/family_evaluation.py --stage native $(RUN_ARGS)
family-docker:
	$(PYTHON) scripts/family_evaluation.py --stage docker $(RUN_ARGS)

extensions:
	$(PYTHON) scripts/search_extensions.py $(RUN_ARGS)
charts:
	$(PYTHON) scripts/plot_search_extensions.py --run $(EVIDENCIAS)
