# Skill: Backend Java 21 & Spring Boot 3 (`backend-java`)

Use this skill when planning, implementing, or reviewing a Java 21 + Spring Boot 3 REST service deployed to Render Free (512 MB RAM) via GitHub Container Registry (`ghcr.io`).

## 1. Spring Boot 3 & Java 21 Architecture
- **Constructor injection only** (never field `@Autowired`).
- Use **immutable Java `record` DTOs** for API requests and responses.
- Validate all incoming payloads with **Jakarta Bean Validation** (`@Valid`, `@NotBlank`, `@NotNull`, `@Size`).
- Centralize error handling in a `@RestControllerAdvice` returning **RFC 7807 `ProblemDetail`** responses without leaking stack traces or internal details.

## 2. API & Persistence Layering
- Maintain strict **Controller -> Service -> Repository** layering.
- Never expose JPA `@Entity` classes directly in REST controller signatures or responses; map explicitly to/from `record` DTOs.
- Define explicit transaction boundaries (`@Transactional` on mutating service methods; `@Transactional(readOnly = true)` for reads).

## 3. Security, Ops & Render Free Containerization
- Exclude `/actuator/**` from public OpenAPI/Swagger specs.
- Set `server.forward-headers-strategy=framework` when running behind TLS-terminating reverse proxies.
- Zero hardcoded secrets or credentials in source or config files; inject via environment variables.
- Expose a fast, zero-DB health endpoint (e.g. `GET /api/ping` or `GET /actuator/health`) responding `< 50ms`, and bind `${PORT:8080}`.

### Multi-Stage `Dockerfile` (Repo Root)
Build `linux/amd64` images with a non-root user and memory flags tuned for Render's 512 MB RAM ceiling:

```dockerfile
FROM --platform=linux/amd64 maven:3.9-eclipse-temurin-21-alpine AS builder
WORKDIR /build
COPY pom.xml .
RUN mvn -B dependency:go-offline
COPY src ./src
RUN mvn -B package -DskipTests

FROM --platform=linux/amd64 eclipse-temurin:21-jre-alpine
WORKDIR /app
RUN addgroup -S app && adduser -S app -G app
COPY --from=builder /build/target/*.jar /app/app.jar
RUN chown app:app /app/app.jar
USER app
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=65.0 -XX:+UseSerialGC -Xss256k -Djava.security.egd=file:/dev/./urandom"
EXPOSE 8080
ENTRYPOINT ["sh", "-c", "exec java -Dserver.port=${PORT:-8080} -jar /app/app.jar"]
```

### Root `render.yaml` Blueprint
```yaml
services:
  - type: web
    name: <repo-name>
    runtime: image
    plan: free
    image:
      url: ghcr.io/ankul01/<repo-name>:latest
    healthCheckPath: <health_path>
```

## 4. Testing & Verification Gate
- Write **JUnit 5** + `MockMvc` / `@WebMvcTest` tests for controllers and unit tests for services.
- Must pass `mvn -B test` cleanly before opening a PR.
