# Default PDFTR PC API image with the pinned BabelDOC inline-image math fix.
# Build is reproducible against official upstream v0.7.1 and a tracked source
# patch. The production Compose service is NOT modified by editing this branch.
FROM rust:1.98-bookworm AS babeldoc-native
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-dev pkg-config libfreetype6-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
ARG BABELDOC_BASE_COMMIT=d922e2b0c5a353bde8731921eb442c07ae75849d
WORKDIR /build
RUN git clone --depth 1 --branch v0.7.1 \
    https://github.com/funstory-ai/BabelDOC.git babeldoc \
    && test "$(git -C babeldoc rev-parse HEAD)" = "$BABELDOC_BASE_COMMIT"
COPY babeldoc-patches/babeldoc-0.7.1-inline-image-math.patch /tmp/inline-image-math.patch
RUN printf '%s  %s\n' \
    2374f5d9d48154e0e90deb88d61c9d2694813b31a1c4f433f5642f3400fb9d76 \
    /tmp/inline-image-math.patch | sha256sum -c - \
    && cd /build/babeldoc \
    && git apply --check /tmp/inline-image-math.patch \
    && git apply /tmp/inline-image-math.patch
# Bring the Dec 3 verified native Rust replacement into this reproducible
# build. This applies on top of the Dec 3 inline patch, not the older Dec 1
# extended Rust patch (which is not a compatible superset).
COPY babeldoc-patches/babeldoc-0.7.1-prose-ligature-bbox.patch /tmp/prose-ligature-bbox.patch
RUN printf '%s  %s\n' \
    4f88750b91023fb0dff079141da6837c3c43c952238315af5531c809b24764f3 \
    /tmp/prose-ligature-bbox.patch | sha256sum -c - \
    && cd /build/babeldoc \
    && git apply --check /tmp/prose-ligature-bbox.patch \
    && git apply /tmp/prose-ligature-bbox.patch
# The Dec 3 Rust patches do not include the Dec 1 Japanese Python CMap
# normalization and reviewed-glossary precedence. Preserve both explicitly.
COPY babeldoc-patches/babeldoc-0.7.1-japanese-cmap-glossary.patch /tmp/japanese-cmap-glossary.patch
RUN printf '%s  %s\n' \
    870d2ae68b33c43ebbe5b73e4d5fe7d0cce579b0ad4991c2b9d39eb016c9d1db \
    /tmp/japanese-cmap-glossary.patch | sha256sum -c - \
    && cd /build/babeldoc \
    && git apply --check /tmp/japanese-cmap-glossary.patch \
    && git apply /tmp/japanese-cmap-glossary.patch
# Fix near-zero-area plain-text grazing of a true footnote fallback line.
# Additive on top of ALL prior verified math, ligature and Japanese patches.
# Refuse an unexpected source or changed patch digest rather than silently
# weakening those earlier protections.
COPY babeldoc-patches/babeldoc-0.7.1-grazing-fallback-layout.patch /tmp/grazing-fallback-layout.patch
RUN printf '%s  %s\n' \
    b429f238f7b0b5c0f589ab303223787621d69ea5b4da8444d1894cfa90f3297e \
    /tmp/grazing-fallback-layout.patch | sha256sum -c - \
    && cd /build/babeldoc \
    && git apply --check /tmp/grazing-fallback-layout.patch \
    && git apply /tmp/grazing-fallback-layout.patch
ENV CARGO_BUILD_JOBS=1 CARGO_INCREMENTAL=0
RUN --mount=type=cache,target=/usr/local/cargo/registry \
    cargo build --locked --release --manifest-path /build/babeldoc/rust/Cargo.toml \
    -p babeldoc-p2-bridge -j 1

FROM python:3.11-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
# Verified byte-for-byte against pdf2zh-next 2.10.2; no external runtime patching.
COPY vendor_patches/patch_siliconflowfree.py /tmp/patch_siliconflowfree.py
RUN python /tmp/patch_siliconflowfree.py
COPY --from=babeldoc-native /build/babeldoc/rust/target/release/lib_rust_il.so \
    /usr/local/lib/python3.11/site-packages/babeldoc/_rust_il.abi3.so
# Include the BabelDOC Python CMap/subset-font and glossary-precedence fixes.
COPY --from=babeldoc-native /build/babeldoc/babeldoc/format/pdf/document_il/backend/pdf_creater.py \
    /usr/local/lib/python3.11/site-packages/babeldoc/format/pdf/document_il/backend/pdf_creater.py
COPY --from=babeldoc-native /build/babeldoc/babeldoc/format/pdf/translation_config.py \
    /usr/local/lib/python3.11/site-packages/babeldoc/format/pdf/translation_config.py
RUN python -c 'from importlib.metadata import version; from babeldoc import _rust_il; assert version("BabelDOC") == "0.7.1"; print("PDFTR patched BabelDOC:",_rust_il.__file__)'
COPY . .
ARG GIT_SHA="unknown"
ARG APP_VERSION="unknown"
ARG IMAGE_DIGEST="unknown"
ENV GIT_SHA=${GIT_SHA}
ENV APP_VERSION=${APP_VERSION}
ENV IMAGE_DIGEST=${IMAGE_DIGEST}
RUN mkdir -p /data/uploads /data/outputs /data/logs /data/work
EXPOSE 8081
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8081"]
