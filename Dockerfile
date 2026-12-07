# SesaMCP with Karakeep's config. No code of its own.
# From 0.6.0 SesaMCP's image is its Go service: one static binary on an empty
# image, no shell. It serves /config/sesamcp.yaml and brings its own HEALTHCHECK.
ARG SESAMCP=ghcr.io/marceltov/sesamcp:0.6.0
FROM ${SESAMCP}
COPY config/ /config/
