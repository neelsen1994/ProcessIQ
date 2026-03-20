import React, { useState, useRef, useEffect } from "react";
import HelpOutlineIcon from "@mui/icons-material/HelpOutline";
import Tooltip from "@mui/material/Tooltip";
import {
  Paper,
  Typography,
  TextField,
  IconButton,
  List,
  ListItem,
  ListItemText,
  Divider,
  Avatar,
  Box
} from "@mui/material";
import SendIcon from "@mui/icons-material/Send";
import SmartToyIcon from "@mui/icons-material/SmartToy";
import PersonIcon from "@mui/icons-material/Person";

const ChatbotBox = () => {
  const [messages, setMessages] = useState([
    {
      id: 1,
      text: "Hallo! Ich bin Ihr Process Mining-Assistent. Wie kann ich Ihnen helfen?",
      sender: "bot",
      timestamp: new Date(),
    },
  ]);
  const [inputValue, setInputValue] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const handleSendMessageCor2 = async () => {
    if (inputValue.trim() === "" || isLoading) return;

    // Add user message
    const userMessage = {
        id: Date.now(),
        text: inputValue,
        sender: "user",
        timestamp: new Date(),
    };
    
    setMessages(prev => [...prev, userMessage]);
    setInputValue("");
    setIsLoading(true);

    // Add placeholder bot message for streaming
    const botMessageId = Date.now() + 1;
    setMessages(prev => [...prev, { 
        id: botMessageId, 
        text: "▌", 
        sender: "bot", 
        timestamp: new Date(),
        isLoading: true 
    }]);

    let reader = null;
    let controller = null;

    try {
        // Create AbortController for timeout handling
        controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 30000); // 30 second timeout

        // Stream from FastAPI with keep-alive headers
        const response = await fetch("http://141.79.232.130:7000/chat", {
            method: "POST",
            headers: { 
                "Content-Type": "application/json",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
            body: JSON.stringify({ question: inputValue }),
            signal: controller.signal,
        });

        clearTimeout(timeoutId);

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        if (!response.body) {
            throw new Error("ReadableStream not supported in this browser");
        }

        reader = response.body.getReader();
        const decoder = new TextDecoder();
        let botText = "";

        while (true) {
            const { done, value } = await reader.read();
            
            if (done) {
                console.log("Stream completed successfully");
                break;
            }

            // Decode the chunk
            const chunk = decoder.decode(value, { stream: true });
            console.log("Received chunk:", chunk); // Debug logging

            // Parse Server-Sent Events format
            //const lines = chunk.split('\n');
            //console.log("Received LINES:", lines); // Debug logging
            //for (const line of lines) {
            if (chunk.startsWith('data: ')) {
              const data = chunk.slice(6);
              console.log(JSON.stringify(data));
              if (data === '[DONE]\n\n') {
                  console.log("Stream completed with DONE signal");
                  continue;
              }
              if (data.startsWith('Error:')) {
                  throw new Error(data.slice(6));
              }
              botText += data;
              // Add space after punctuation if missing
              //if (botText.length > 1) {
              //  const lastChar = botText[botText.length - 1];
              //  const secondLastChar = botText[botText.length - 2];
              //  
              //  // If punctuation is followed by a letter (no space), add space
              //  if (['.', ',', '!', '?', ';', ':'].includes(secondLastChar) && 
              //      /[a-zA-Z]/.test(lastChar)) {
              //      // Insert space before the last character
              //      botText = botText.slice(0, -1) + ' ' + lastChar;
              //  }
              //}
            }
            //}

            // Update the bot message
            setMessages(prev =>
                prev.map(m => 
                    m.id === botMessageId 
                        ? { ...m, text: botText + "▌", isLoading: true } 
                        : m
                )
            );

            // Small delay to prevent UI blocking
            await new Promise(resolve => setTimeout(resolve, 10));
        }

        // Final update after stream completes
        setMessages(prev =>
            prev.map(m => 
                m.id === botMessageId 
                    ? { ...m, text: botText, isLoading: false } 
                    : m
            )
        );

    } catch (error) {
        console.error("Error in streaming:", error);
        
        if (error.name === 'AbortError') {
            setMessages(prev =>
                prev.map(m => 
                    m.id === botMessageId 
                        ? { 
                            ...m, 
                            text: "Zeitüberschreitung der Verbindung. Bitte versuchen Sie es erneut.",
                            isLoading: false 
                        } 
                        : m
                )
            );
        } else {
            setMessages(prev =>
                prev.map(m => 
                    m.id === botMessageId 
                        ? { 
                            ...m, 
                            text: "Verbindungsproblem. Bitte versuchen Sie es später erneut.",
                            isLoading: false 
                        } 
                        : m
                )
            );
        }
    } finally {
        // Cleanup resources
        if (reader) {
            try {
                await reader.cancel();
                reader.releaseLock();
            } catch (e) {
                console.error("Error cleaning up reader:", e);
            }
        }
        setIsLoading(false);
    }
  };

  const handleSendMessageCorrected = async () => {
    if (inputValue.trim() === "" || isLoading) return;

    // Add user message
    const userMessage = {
        id: Date.now(),
        text: inputValue,
        sender: "user",
        timestamp: new Date(),
    };
    
    setMessages(prev => [...prev, userMessage]);
    setInputValue("");
    setIsLoading(true);

    // Add placeholder bot message for streaming
    const botMessageId = Date.now() + 1;
    setMessages(prev => [...prev, { 
        id: botMessageId, 
        text: "▌", 
        sender: "bot", 
        timestamp: new Date(),
        isLoading: true 
    }]);

    try {
        // Stream from FastAPI
        const response = await fetch("http://141.79.232.130:8001/test-stream", {
            method: "POST",
            headers: { 
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive"
            },
            body: JSON.stringify({ question: inputValue }),
        });

        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }

        if (!response.body) {
            throw new Error("ReadableStream not supported in this browser");
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let botText = "";

        try {
            while (true) {
                const { done, value } = await reader.read();
                
                if (done) {
                    // Stream completed
                    break;
                }

                // Decode the chunk and add to the bot text
                const chunk = decoder.decode(value, { stream: true });
                botText += chunk;

                // Update the bot message progressively
                setMessages(prev =>
                    prev.map(m => 
                        m.id === botMessageId 
                            ? { ...m, text: botText + "▌", isLoading: true } 
                            : m
                    )
                );

                // Small delay to allow React to update UI
                await new Promise(resolve => setTimeout(resolve, 10));
            }

            // Final update after stream completes
            setMessages(prev =>
                prev.map(m => 
                    m.id === botMessageId 
                        ? { ...m, text: botText, isLoading: false } 
                        : m
                )
            );

        } finally {
            // Always release the reader
            reader.releaseLock();
        }

    } catch (error) {
        console.error("Error fetching response:", error);
        setMessages(prev =>
            prev.map(m => 
                m.id === botMessageId 
                    ? { 
                        ...m, 
                        text: "Entschuldigung, es gab ein Problem mit der Verbindung. Bitte versuchen Sie es später erneut.",
                        isLoading: false 
                    } 
                    : m
            )
        );
    } finally {
        setIsLoading(false);
    }
  };

  const handleSendMessage = async () => {
    if (inputValue.trim() === "" || isLoading) return;

    // Add user message
    const userMessage = {
      id: Date.now(),
      text: inputValue,
      sender: "user",
      timestamp: new Date(),
    };
    
    setMessages(prev => [...prev, userMessage]);
    setInputValue("");
    setIsLoading(true);

    // Add placeholder bot message for streaming
    const botMessageId = Date.now() + 1;
    setMessages(prev => [...prev, { 
      id: botMessageId, 
      text: "▌", 
      sender: "bot", 
      timestamp: new Date(),
      isLoading: true 
    }]);

    try {
      // Stream from FastAPI
      const response = await fetch("http://141.79.232.130:8001/chat", {
        method: "POST",
        headers: { 
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ question: inputValue }),
      });

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let botText = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        // Decode the chunk and add to the bot text
        const chunk = decoder.decode(value, { stream: true });
        botText += chunk;

        // Update the bot message progressively
        setMessages(prev =>
          prev.map(m => 
            m.id === botMessageId 
              ? { ...m, text: botText, isLoading: false } 
              : m
          )
        );
      }

      // Final decode to catch any remaining text
      const finalText = decoder.decode();
      if (finalText) {
        botText += finalText;
        setMessages(prev =>
          prev.map(m => 
            m.id === botMessageId 
              ? { ...m, text: botText, isLoading: false } 
              : m
          )
        );
      }
    } catch (error) {
      console.error("Error fetching response:", error);
      setMessages(prev =>
        prev.map(m => 
          m.id === botMessageId 
            ? { 
                ...m, 
                text: "Entschuldigung, es gab ein Problem mit der Verbindung. Bitte versuchen Sie es später erneut.",
                isLoading: false 
              } 
            : m
        )
      );
    } finally {
      setIsLoading(false);
    }
  };

    // Alternative approach using ReadableStream
  const handleSendMessageAlternative = async () => {
    if (inputValue.trim() === "" || isLoading) return;

    // Add user message
    const userMessage = {
      id: Date.now(),
      text: inputValue,
      sender: "user",
      timestamp: new Date(),
    };
    
    setMessages(prev => [...prev, userMessage]);
    setInputValue("");
    setIsLoading(true);

    // Add placeholder bot message for streaming
    const botMessageId = Date.now() + 1;
    setMessages(prev => [...prev, { 
      id: botMessageId, 
      text: "▌", // Cursor indicator
      sender: "bot", 
      timestamp: new Date(),
    }]);

    try {
      const response = await fetch("http://141.79.232.130:8001/chat", {
        method: "POST",
        headers: { 
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ question: inputValue }),
      });

      if (!response.ok) {
        throw new Error(`HTTP error! status: ${response.status}`);
      }

      // Create a readable stream from the response body
      const stream = response.body;
      const reader = stream.getReader();
      const decoder = new TextDecoder();
      let accumulatedText = "";

      // Process each chunk as it arrives
      const processChunk = ({ done, value }) => {
        if (done) {
          setIsLoading(false);
          return;
        }

        // Decode and add to accumulated text
        const text = decoder.decode(value, { stream: true });
        accumulatedText += text;
        
        // Update the UI with the new text
        setMessages(prev =>
          prev.map(m => 
            m.id === botMessageId 
              ? { ...m, text: accumulatedText } 
              : m
          )
        );

        // Read the next chunk
        return reader.read().then(processChunk);
      };

      // Start reading the stream
      reader.read().then(processChunk);
      
    } catch (error) {
      console.error("Error fetching response:", error);
      setMessages(prev =>
        prev.map(m => 
          m.id === botMessageId 
            ? { 
                ...m, 
                text: "Entschuldigung, es gab ein Problem mit der Verbindung. Bitte versuchen Sie es später erneut.",
              } 
            : m
        )
      );
      setIsLoading(false);
    }
  };

//const ChatbotBox = () => {
//  const [messages, setMessages] = useState([
//    {
//      id: 1,
//      text: "Hallo! Ich bin Ihr Process Mining-Assistent. Wie kann ich Ihnen helfen?",
//      sender: "bot",
//      timestamp: new Date(),
//    },
//  ]);
//  const [inputValue, setInputValue] = useState("");
//  const messagesEndRef = useRef(null);
//
//  const scrollToBottom = () => {
//    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
//  };
//
//  useEffect(() => {
//    scrollToBottom();
//  }, [messages]);
//
//  const handleSendMessage = async () => {
//    if (inputValue.trim() === "") return;
//
//    // Add user message
//    const userMessage = {
//      id: messages.length + 1,
//      text: inputValue,
//      sender: "user",
//      timestamp: new Date(),
//    };
//    
//    setMessages([...messages, userMessage]);
//    setInputValue("");
//
//    // Add placeholder bot message for streaming
//    const botMessageId = messages.length + 2;
//    setMessages(prev => [...prev, { id: botMessageId, text: "", sender: "bot", timestamp: new Date() }]);
//
//    // Stream from FastAPI
//    const response = await fetch("http://141.79.232.130:8001/chat", {
//      method: "POST",
//      headers: { "Content-Type": "application/json" },
//      body: JSON.stringify({ question: inputValue }),
//    });
//  
//    const reader = response.body.getReader();
//    const decoder = new TextDecoder("utf-8");
//  
//    let botText = "";
//
//    while (true) {
//      const { done, value } = await reader.read();
//      if (done) break;
//  
//      botText += decoder.decode(value, { stream: true });
//  
//      // Update the bot message progressively
//      setMessages(prev =>
//        prev.map(m => (m.id === botMessageId ? { ...m, text: botText } : m))
//      );
//    }
//
//    // Simulate bot response after a short delay
//    //setTimeout(() => {
//    //  const botResponse = {
//    //    id: messages.length + 2,
//    //    text: getBotResponse(inputValue),
//    //    sender: "bot",
//    //    timestamp: new Date(),
//    //  };
//    //  setMessages(prev => [...prev, botResponse]);
//    //}, 1000);
//  };

  const getBotResponse = (userInput) => {
    const input = userInput.toLowerCase();
    
    if (input.includes("engpass") || input.includes("bottleneck")) {
      return "Engpässe sind Aktivitäten, die den Gesamtprozess verlangsamen. Sie können durch lange Wartezeiten oder Ressourcenmangel verursacht werden.";
    } else if (input.includes("dauer") || input.includes("durchschnitt")) {
      return "Die durchschnittliche Falldauer wird aus der Gesamtzeit aller abgeschlossenen Fälle berechnet. Sie hilft bei der Identifizierung von Ineffizienzen.";
    } else if (input.includes("prozess") || input.includes("verbessern")) {
      return "Um Prozesse zu verbessern, konzentrieren Sie sich auf Engpässe, automatisieren Sie repetitive Aufgaben und standardisieren Sie Workflows.";
    } else if (input.includes("filter") || input.includes("pfad")) {
      return "Gefilterte Pfade zeigen weniger häufige Prozessvarianten an. Diese können auf Ausnahmen oder Sonderfälle hinweisen.";
    } else {
      return "Ich verstehe Ihre Frage. Für detaillierte Prozessanalysen empfehle ich, die Visualisierungen und Metriken auf diesem Dashboard zu untersuchen.";
    }
  };

  const handleKeyPress = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSendMessageCor2();  //handleSendMessage();
    }
  };

  return (
    <Paper 
      elevation={3}
      sx={{
        height: "100%",
        display: "flex",
        flexDirection: "column",
        backgroundColor: "#fafafa",
      }}
    >
      <Box sx={{ p: 2, borderBottom: 1, borderColor: "divider", backgroundColor: "#1976d2", color: "white", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <Typography variant="h6" sx={{ display: "flex", alignItems: "center" }}>
          <SmartToyIcon sx={{ mr: 1 }} />
          Process Mining Assistant
        </Typography>
        <Tooltip
          title={
            <Box>
              <Typography sx={{
          fontWeight: 700,
          fontSize: "1.1rem",
          mb: 1
        }} >💡 Beispiel-Fragen:</Typography>
              <ul style={{ paddingLeft: "20px", margin: "6px 0", fontSize: "0.95rem" }}>
                <li>„Zeig mir den häufigsten Prozesspfad.“</li>
                <li>„Wo sind meine Bottlenecks?“</li>
                <li>„Wie lange dauert der Prozess durchschnittlich?“</li>
                <li>„Welche Aktivität kostet am meisten?“</li>
              </ul>
            </Box>
          }
          arrow
          placement="left"
        >
          <IconButton size="small" sx={{ color: "white" }}>
            <HelpOutlineIcon />
          </IconButton>
        </Tooltip>
      </Box>

      <Box sx={{ flex: 1, overflow: "auto", p: 1 }}>
        <List sx={{ width: "100%" }}>
          {messages.map((message) => (
            <ListItem key={message.id} sx={{ 
              display: "flex", 
              justifyContent: message.sender === "user" ? "flex-end" : "flex-start",
              px: 1 
            }}>
              <Box sx={{ 
                display: "flex", 
                flexDirection: message.sender === "user" ? "row-reverse" : "row",
                alignItems: "flex-start",
                maxWidth: "80%"
              }}>
                <Avatar sx={{ 
                  width: 32, 
                  height: 32, 
                  mx: 1,
                  bgcolor: message.sender === "user" ? "primary.main" : "secondary.main"
                }}>
                  {message.sender === "user" ? <PersonIcon /> : <SmartToyIcon />}
                </Avatar>
                <Paper 
                  elevation={1}
                  sx={{ 
                    p: 1.5,
                    bgcolor: message.sender === "user" ? "primary.light" : "grey.100",
                    color: message.sender === "user" ? "primary.contrastText" : "text.primary",
                    borderRadius: message.sender === "user" 
                      ? "18px 18px 4px 18px" 
                      : "18px 18px 18px 4px",
                    whiteSpace: 'pre-wrap',
                  }}
                >
                  <ListItemText 
                    primary={message.text} 
                    secondary={new Date(message.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                    secondaryTypographyProps={{ 
                      sx: { 
                        fontSize: '0.7rem', 
                        textAlign: message.sender === "user" ? "right" : "left",
                        color: message.sender === "user" ? "primary.contrastText" : "text.secondary",
                        opacity: 0.7
                      } 
                    }}
                  />
                </Paper>
              </Box>
            </ListItem>
          ))}
          <div ref={messagesEndRef} />
        </List>
      </Box>

      <Divider />
      
      <Box sx={{ p: 1.5, display: "flex", alignItems: "center" }}>
        <TextField
          fullWidth
          variant="outlined"
          placeholder="Frage stellen..."
          size="small"
          value={inputValue}
          onChange={(e) => setInputValue(e.target.value)}
          onKeyPress={handleKeyPress}
          multiline
          maxRows={3}
          sx={{ mr: 1 }}
        />
        <IconButton 
          color="primary" 
          onClick={handleSendMessageCor2}
          disabled={inputValue.trim() === ""}
        >
          <SendIcon />
        </IconButton>
      </Box>
    </Paper>
  );
};

export default ChatbotBox;