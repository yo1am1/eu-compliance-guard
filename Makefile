# The tool refuses paths through symbolic links, and on macOS $TMPDIR is one (/var -> /private/var).
export TMPDIR := $(shell cd "$${TMPDIR:-/tmp}" && pwd -P)

.PHONY: check contracts plugin-check verify-hosts eval e2e package semantic-check readme-images
check:
	uv run --locked python -m unittest discover -s tests -v
	uv run --locked python -m eu_compliance_guard.schema --check
contracts:
	uv run --locked python -m eu_compliance_guard.schema
readme-images:
	uv run --locked --with pillow --with playwright python scripts/readme_images.py
e2e:
	uv run --locked python scripts/e2e.py
# Build the archives, then run the end-to-end test on the installed wheel instead of the checkout.
package:
	rm -rf dist
	uv build
	uv run --isolated --no-project --with dist/*.whl python scripts/e2e.py
semantic-check:
	uv run --locked --extra semantic python -m eu_compliance_guard semantic setup
	EUCG_SEMANTIC=on uv run --locked --extra semantic python -m unittest discover -s tests -p 'test_semantic.py' -v
	EUCG_SEMANTIC=on uv run --locked --extra semantic python -m eu_compliance_guard.evaluation
plugin-check:
	claude plugin validate .
	claude plugin test .
verify-hosts:
	uv run --locked --no-dev python scripts/verify_hosts.py --consent
eval:
	uv run --locked python -m eu_compliance_guard.evaluation
