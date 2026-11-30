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
    0deb3d684f5858932d30764d40b06cca556e82dea77e504bb4a26df1587ff28c \
    /tmp/inline-image-math.patch | sha256sum -c - \
    && cd /build/babeldoc \
    && git apply --check /tmp/inline-image-math.patch \
    && git apply /tmp/inline-image-math.patch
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
