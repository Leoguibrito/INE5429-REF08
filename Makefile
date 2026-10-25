EQUIPE ?= a
PORTA ?= 8001
PYTHON ?= python3
INSTANCIA ?= local
TAMANHO ?= 1000
LIMIAR ?= 0.30
LOCAL_ARGS = --instance $(INSTANCIA) --port $(PORTA) --size $(TAMANHO) --threshold $(LIMIAR)

.PHONY: up down demo test unit data report local-up local-down local-test local-demo local-reset partial3
up:
	$(PYTHON) scripts/manage.py up --equipe $(EQUIPE) --port $(PORTA)
down:
	$(PYTHON) scripts/manage.py down --equipe $(EQUIPE)
demo:
	$(PYTHON) scripts/demo.py --base-url http://127.0.0.1:$(PORTA) --credentials .secrets/$(EQUIPE)/credentials.json
test:
	$(PYTHON) -m pytest -q
unit:
	$(PYTHON) -m pytest -q -m "not integration"
data:
	$(PYTHON) -m minicic.data generate --output runtime/dataset.json
report:
	cd Relatorio && latexmk -pdf -interaction=nonstopmode -halt-on-error -file-line-error main.tex
local-up:
	$(PYTHON) scripts/local_runtime.py up $(LOCAL_ARGS)
local-down:
	$(PYTHON) scripts/local_runtime.py down $(LOCAL_ARGS)
local-test:
	$(PYTHON) scripts/local_runtime.py test $(LOCAL_ARGS)
local-demo:
	$(PYTHON) scripts/demo.py --credentials .secrets/$(INSTANCIA)/credentials.json --base-url http://127.0.0.1:$(PORTA) --output evidencias/parcial3/demo.json

local-reset:
	$(PYTHON) scripts/local_runtime.py reset $(LOCAL_ARGS) --confirm $(CONFIRMAR)
partial3:
	$(PYTHON) scripts/experiments.py
