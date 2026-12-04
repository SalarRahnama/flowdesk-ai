FROM public.ecr.aws/docker/library/postgres:17-bookworm@sha256:1eff563f6c868b9b433566e9f3cf6e5c79fbd3b95bf70ec7277d376cdbfc50d7
ADD --checksum=sha256:e213e55cd6c9a91d285b79c63f6b2fdd619cffbca29ceb5355ecff93e625858a https://apt.postgresql.org/pub/repos/apt/pool/main/p/pgvector/postgresql-17-pgvector_0.8.7-2.pgdg12+1_amd64.deb /tmp/pgvector.deb
RUN dpkg -i /tmp/pgvector.deb && rm /tmp/pgvector.deb
