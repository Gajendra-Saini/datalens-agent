FROM node:22-alpine

WORKDIR /app
COPY ui/package.json ./
RUN npm install
COPY ui/ ./

EXPOSE 5173
CMD ["npm", "run", "dev"]
