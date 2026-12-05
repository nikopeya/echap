import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  // Seuls les services utiles à ÉCHAP sont conservés :
  // 1. PostgreSQL (Lakebase) pour la persistance relationnelle
  // 2. Object Storage (S3) pour le stockage des PDFs, documents et images des testeurs
  buckets: {
    documents: { access: "private" },
  },
  branch: (branch) => {
    if (branch.isDefault) {
      return {};
    }
    if (!branch.exists) {
      return { ttl: "7d" };
    }
    return {};
  },
});
