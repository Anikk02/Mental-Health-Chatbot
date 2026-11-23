import React from "react";
import { motion } from "framer-motion";

export default function StatusMessage({ kind = "loading", children }) {
  const className = kind === "error" ? "status-error" : "muted";
  const role = kind === "error" ? "alert" : "status";

  return (
    <motion.div
      className={className}
      role={role}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.2 }}
    >
      {children}
    </motion.div>
  );
}
