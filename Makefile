# One command per thing a newcomer needs. `make check` is the one a reviewer runs.
#
# Nothing here needs a database server, a container, or AWS: the colony, the studies and every
# test run on SQLite out of the box. Only the assistants and the intake tab need Bedrock.

PYTHON ?= .venv/bin/python
NPM    ?= npm

.PHONY: help setup demo test test-frontend check run clean

help:
	@echo "make setup   create .venv, install Python and Node dependencies, migrate"
	@echo "make demo    seed a workspace of synthetic mice, matings, litters and a study"
	@echo "make test    the Django suite"
	@echo "make check   both suites and a production build of the frontend"
	@echo "make run     Django on :8000 (run 'npm run dev' in frontend/ for the UI on :5173)"

setup:
	python3 -m venv .venv
	$(PYTHON) -m pip install --quiet --upgrade pip
	$(PYTHON) -m pip install --quiet -r requirements.txt
	$(PYTHON) manage.py migrate
	cd frontend && $(NPM) install --silent
	@echo
	@echo "Ready. 'make demo' fills it with synthetic data, 'make check' runs everything."

demo:
	$(PYTHON) manage.py seed_demo

test:
	$(PYTHON) manage.py test

test-frontend:
	cd frontend && $(NPM) test -- --run

check: test test-frontend
	cd frontend && $(NPM) run build
	@echo
	@echo "Backend, frontend and the production build are all clean."

run:
	$(PYTHON) manage.py runserver

clean:
	rm -rf frontend/dist frontend/node_modules .venv db.sqlite3
