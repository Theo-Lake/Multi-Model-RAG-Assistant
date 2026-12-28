package com.example.orchestrator.dto.message;

import com.example.orchestrator.model.MessageRole;
import java.util.List;

public class CreateMessageRequest {
  private String content;
  private MessageRole role;
  private String model;
  private List<String> models; // used by the council: the 2 models to compare
  private String documentUrl; // set while an uploaded PDF is the source, otherwise MARP

  public String getDocumentUrl() {
    return documentUrl;
  }

  public void setDocumentUrl(String documentUrl) {
    this.documentUrl = documentUrl;
  }

  public List<String> getModels() {
    return models;
  }

  public void setModels(List<String> models) {
    this.models = models;
  }

  public String getContent() {
    return content;
  }

  public void setContent(String content) {
    this.content = content;
  }

  public String getModel() {
    return model;
  }

  public void setModel(String model) {
    this.model = model;
  }

  public MessageRole getRole() {
    return role;
  }

  public void setRole(MessageRole role) {
    this.role = role;
  }
}
