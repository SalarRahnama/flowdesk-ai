FROM public.ecr.aws/docker/library/node:24.23.0-bookworm-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS base
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /app

FROM base AS build
ADD --checksum=sha256:fcff7ecad46365d356718a40a88a72b4c02eae9d075d567e032697d769f3d999 https://github.com/pnpm/pnpm/releases/download/v12.4.0/pnpm-linux-x64.tar.gz /tmp/pnpm.tar.gz
RUN mkdir /tmp/pnpm && tar -xzf /tmp/pnpm.tar.gz -C /tmp/pnpm \
    && install "$(find /tmp/pnpm -type f -name pnpm -print -quit)" /usr/local/bin/pnpm \
    && test "$(pnpm --version)" = 12.4.0
COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY next.config.ts tsconfig.json eslint.config.mjs ./
COPY src ./src
RUN pnpm build

FROM base AS runtime
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
CMD ["node", "server.js"]
