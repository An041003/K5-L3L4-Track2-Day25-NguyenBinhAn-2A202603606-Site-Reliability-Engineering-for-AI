PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

.PHONY: setup check baseline chaos fairness ramp burn all serve submit-check test

setup:
	$(PYTHON) -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt
check:
	$(PYTHON) check_setup.py
baseline chaos fairness ramp burn all serve:
	$(PYTHON) lab.py $@
submit-check:
	$(PYTHON) -m labkit
test:
	$(PYTHON) -m pytest -q tests
