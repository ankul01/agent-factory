import dotenv from "dotenv";

dotenv.config({ path: ".env.local" });
dotenv.config({ path: ".env" });

async function main() {
  const url = process.env.DIRECT_DATABASE_URL || process.env.DATABASE_URL;
  if (!url) {
    throw new Error("DIRECT_DATABASE_URL or DATABASE_URL is required to run seed.");
  }

  console.log(
    "No default project seeded. Add a target repository from the dashboard (Add / Bootstrap Project).",
  );
}

main().catch((err: unknown) => {
  console.error("Seed failed:", err);
  process.exit(1);
});