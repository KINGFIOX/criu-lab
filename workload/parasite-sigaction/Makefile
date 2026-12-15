CC ?= cc
CFLAGS ?= -O2 -g -Wall -Wextra
OUT := .build

.PHONY: all run clean
all: $(OUT)/demo $(OUT)/target

run: all
	$(RUNNER) ./$(OUT)/demo

$(OUT):
	mkdir -p $@

$(OUT)/target: target.c | $(OUT)
	$(CC) $(CFLAGS) -o $@ $<

# parasite blob: raw, no libc, position-independent, only .text kept.
# parasite.lds places parasite_main (in .text.entry) at offset 0 and discards
# .eh_frame/.comment/.data so the blob is exactly the machine code.
$(OUT)/parasite.bin: parasite.c parasite.h parasite.lds | $(OUT)
	$(CC) $(CFLAGS) -nostdlib -ffreestanding -fno-stack-protector -fno-unwind-tables \
		-fno-asynchronous-unwind-tables -fcf-protection=none -fPIE \
		-Wl,--oformat=binary -Wl,-T,parasite.lds \
		-o $@ $<

# objcopy the raw blob into an object so demo.c can link extern symbols.
# The symbol name is derived from the INPUT PATH with non-alphanumerics
# replaced by '_'. Since the input is ".build/parasite.bin", objcopy names the
# symbols _binary__build_parasite_bin_start/end/size. Only start/end are
# relative (address-like) symbols and can be subtracted; size is absolute and
# unusable in position-independent code, so demo.c computes end - start.
$(OUT)/parasite_blob.o: $(OUT)/parasite.bin
	objcopy -I binary -O elf64-x86-64 \
		--redefine-sym _binary__build_parasite_bin_start=parasite_blob \
		--redefine-sym _binary__build_parasite_bin_end=parasite_blob_end \
		$< $@

$(OUT)/demo: demo.c mini_compel.c mini_compel.h parasite.h $(OUT)/parasite_blob.o | $(OUT)
	$(CC) $(CFLAGS) -o $@ demo.c mini_compel.c $(OUT)/parasite_blob.o

clean:
	$(RM) -r $(OUT)
