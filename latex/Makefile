MAIN := Thesis
BUILD := build
SOURCES := $(MAIN).tex $(wildcard Tex/*.tex Style/* Biblio/* Img/*)
COMPILE := xelatex -no-shell-escape -halt-on-error -interaction=nonstopmode -output-directory=$(BUILD) $(MAIN).tex

.DELETE_ON_ERROR:
.PHONY: all clean

all: $(BUILD)/$(MAIN).pdf

$(BUILD)/$(MAIN).pdf: $(SOURCES) Makefile | $(BUILD)
	$(COMPILE)
	bibtex $(BUILD)/$(MAIN)
	$(COMPILE)
	$(COMPILE)

$(BUILD):
	mkdir -p $@

clean:
	$(RM) $(addprefix $(BUILD)/$(MAIN).,aux bbl blg log out toc synctex.gz pdf)