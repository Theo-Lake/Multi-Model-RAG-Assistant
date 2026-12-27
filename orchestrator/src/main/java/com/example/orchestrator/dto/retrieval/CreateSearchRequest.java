package com.example.orchestrator.dto.retrieval;

import com.fasterxml.jackson.annotation.JsonProperty;

public class CreateSearchRequest {

  private String query;
  private int k;

  // Search only this uploaded document. Not set: search only MARP.
  @JsonProperty("document_url")
  private String documentUrl;

  public CreateSearchRequest() {}

  public CreateSearchRequest(String query, int k) {
    this.query = query;
    this.k = k;
  }

  public String getQuery() {
    return query;
  }

  public void setQuery(String query) {
    this.query = query;
  }

  public int getK() {
    return k;
  }

  public void setK(int k) {
    this.k = k;
  }

  public String getDocumentUrl() {
    return documentUrl;
  }

  public void setDocumentUrl(String documentUrl) {
    this.documentUrl = documentUrl;
  }
}
