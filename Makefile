.PHONY: build build-hook build-player build-java test test-hook test-java test-access test-firmware test-probe deploy uninstall clean

PYTHONPATH_TOOLS := data/tools/python

build: build-hook build-player build-java

build-hook:
	PYTHONPATH=$(PYTHONPATH_TOOLS) python3 src/airplay-hook/build.py
	PYTHONPATH=$(PYTHONPATH_TOOLS) python3 src/airplay-hook/verify_elf.py src/airplay-hook/build/libp2873_observer.so

build-player:
	python3 src/cluster-player/build.py

build-java:
	python3 src/java-patch/build_patch.py

test: test-hook test-java test-access test-firmware test-probe

test-hook:
	python3 src/airplay-hook/test_observer.py

test-java:
	python3 src/java-patch/test_patch.py

test-access:
	python3 -m unittest discover -s tools/vehicle-access -p 'test_*.py' -v

test-firmware:
	python3 -m unittest discover -s tools/firmware -p 'test_*.py' -v

test-probe:
	python3 tools/display-probe/tests/run.py

deploy:
	bash deploy/deploy.sh

uninstall:
	bash deploy/uninstall.sh

clean:
	rm -rf src/airplay-hook/build src/cluster-player/build src/java-patch/build
