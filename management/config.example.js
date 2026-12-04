// Copy to config.js and fill in. Values come from
// Firebase console -> Project settings -> General -> Your apps -> Web app.
window.HOTEL_CONFIG = {
  firebase: {
    apiKey: "…",
    authDomain: "your-project.firebaseapp.com",
    projectId: "your-project",
  },
  hotelName: "Derycode Hotel",
  currency: "UGX",
  // The branches this dashboard may read. Each is a tenant path in Firestore.
  tenants: ["main-hotel"],
};
