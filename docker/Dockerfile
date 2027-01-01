# Builds and tests the Rust widget on the distribution it targets.
#   docker build -f docker/Dockerfile -t gaugelet-test . && docker run --rm gaugelet-test
FROM rust:1-slim-trixie AS rust
RUN rustup component add clippy rustfmt

FROM ubuntu:22.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates gcc libc6-dev pkg-config libgtk-3-dev fonts-cantarell \
        xvfb openbox xdotool x11-utils imagemagick python3-minimal \
    && rm -rf /var/lib/apt/lists/*
COPY --from=rust /usr/local/cargo /usr/local/cargo
COPY --from=rust /usr/local/rustup /usr/local/rustup
ENV CARGO_HOME=/usr/local/cargo RUSTUP_HOME=/usr/local/rustup \
    PATH=/usr/local/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    CARGO_PROFILE_DEV_DEBUG=0 CARGO_PROFILE_TEST_DEBUG=0
WORKDIR /w

# Dependencies first, so editing src/ does not recompile GTK.
COPY Cargo.toml Cargo.lock ./
RUN mkdir src && echo 'fn main() {}' > src/main.rs \
    && cargo build --release --locked \
    && cargo test --no-run --locked \
    && cargo clippy --all-targets --locked

COPY . .
RUN touch src/main.rs && cargo build --release --locked
CMD ["docker/test.sh"]
