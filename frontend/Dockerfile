FROM node:20-alpine AS build

WORKDIR /app

COPY package*.json ./
# 国内构建加速：npm 换 npmmirror 源（NAS 实测 7MB/s，官方源 ~1.3MB/s）
RUN npm config set registry https://registry.npmmirror.com
RUN npm ci

COPY . ./

ARG VUE_APP_API_BASE
ARG VUE_APP_API_SERVER
ENV VUE_APP_API_BASE=${VUE_APP_API_BASE}
ENV VUE_APP_API_SERVER=${VUE_APP_API_SERVER}

RUN npm run build

FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
