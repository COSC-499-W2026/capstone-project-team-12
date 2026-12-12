# The M1 deliverable's demo page and its /api proxy in one small image, so `docker compose up` serves the page
# at http://localhost:5173 with no Node.js on the machine. nginx:alpine is built for amd64 and arm64.
FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html styles.css *.js /usr/share/nginx/html/
