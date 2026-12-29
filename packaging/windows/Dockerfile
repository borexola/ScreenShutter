# The MinGW compiler for the launcher, actions.dll and the stand-in DLLs. Pinned by digest (debian:13 of 2026-12-18).
FROM debian:13@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends gcc-mingw-w64-ucrt64 >/dev/null && rm -rf /var/lib/apt/lists/*
