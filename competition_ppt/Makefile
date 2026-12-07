# 智标 AI 路演 PPT 构建
LATEX  ?= /Library/TeX/texbin/xelatex
BUILD  := build
MAIN   := main

.PHONY: all clean once watch pdf

all: $(BUILD)/$(MAIN).pdf

$(BUILD)/$(MAIN).pdf: $(MAIN).tex theme/*.sty sections/*.tex
	@mkdir -p $(BUILD)
	$(LATEX) -interaction=nonstopmode -halt-on-error -output-directory=$(BUILD) $(MAIN).tex > $(BUILD)/run1.log
	$(LATEX) -interaction=nonstopmode -halt-on-error -output-directory=$(BUILD) $(MAIN).tex > $(BUILD)/run2.log
	@echo "built: $(BUILD)/$(MAIN).pdf"

pdf: $(BUILD)/$(MAIN).pdf

once:
	@mkdir -p $(BUILD)
	$(LATEX) -interaction=nonstopmode -output-directory=$(BUILD) $(MAIN).tex

clean:
	rm -rf $(BUILD)
