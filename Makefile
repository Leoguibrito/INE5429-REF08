EQUIPE ?= a
PORTA ?= 8001
PYTHON ?= python3

.PHONY: up down demo test unit data report local-up local-down local-test local-demo
up:
	$(PYTHON) scripts/manage.py up --equipe $(EQUIPE) --port $(PORTA)
down:
	$(PYTHON) scripts/manage.py down --equipe $(EQUIPE)
demo:
	$(PYTHON) scripts/demo.py --base-url http://127.0.0.1:$(PORTA) --credentials .secrets/$(EQUIPE)/credentials.json
test:
	$(PYTHON) -m pytest -q
unit:
	$(PYTHON) -m pytest -q tests/test_data.py
data:
	$(PYTHON) -m minicic.data generate --output runtime/dataset.json
report:
	cd Relatorio && latexmk -pdf -interaction=nonstopmode -halt-on-error -file-line-error relatorio-ref08-parcial2.tex
local-up:
	$(PYTHON) scripts/local_runtime.py up
local-down:
	$(PYTHON) scripts/local_runtime.py down
local-test:
	$(PYTHON) scripts/local_runtime.py test
local-demo:
	$(PYTHON) scripts/demo.py --credentials .secrets/local/credentials.json
