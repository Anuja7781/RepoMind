const mongoose = require("mongoose");

const userSchema = new mongoose.Schema({
  email: { type: String, required: true, unique: true },
  profile: {
    displayName: String,
    tags: [String]
  }
});

const User = mongoose.model("User", userSchema);
